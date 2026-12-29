"""A client that hangs up gets no second log line blaming the proxy.

Found by sending a blocked request and resetting the connection before reading the reply -
what a browser cancel, a port scanner or an impatient client does. One request produced two
log lines: the correct `block / host_not_allowed`, and then `error / upstream_error,
proxy_error: ConnectionResetError`. `vajra egress log` counted both, so a firewall that had
decided every request correctly read as one that was also failing, and the terminal printed
"ERROR: the proxy failed on ..." for something the proxy had not got wrong.
"""

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from vajra.egress import Policy  # noqa: E402
from vajra.egress_proxy import ThreadedServer, make_handler  # noqa: E402


class ClientReset(unittest.TestCase):
    def setUp(self):
        handle, self.log = tempfile.mkstemp(suffix=".log")
        os.close(handle)
        open(self.log, "w").close()
        self.proxy = ThreadedServer(("127.0.0.1", 0), make_handler(
            Policy({"allow": ["api.github.com"], "secrets": []}), self.log))
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.port = self.proxy.server_address[1]

    def tearDown(self):
        self.proxy.shutdown()
        self.proxy.server_close()
        os.unlink(self.log)

    def _logged(self):
        with open(self.log, encoding="utf-8") as fh:
            return [line for line in fh if line.strip()]

    def _request_then_reset(self):
        before = len(self._logged())
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall(b"GET http://evil.example/x HTTP/1.1\r\nHost: evil.example\r\n\r\n")
        # Wait for the decision to be written before resetting. Without this the reset races
        # the read: on Windows the RST arrives first, the proxy never sees a request, and the
        # test measured zero lines instead of the fault it is about - a reset socket meeting
        # the reply the proxy writes after deciding.
        for _ in range(200):
            if len(self._logged()) > before:
                break
            time.sleep(0.01)
        # SO_LINGER 0 makes close() send RST, so the reply the proxy writes meets a reset
        # socket - the shape that produced the second line
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        sock.close()

    def test_a_client_that_resets_leaves_one_block_and_no_error(self):
        for _ in range(3):
            self._request_then_reset()
        time.sleep(1.0)
        with open(self.log, encoding="utf-8") as fh:
            lines = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(lines), 3, "one request produced more than one log line: %r"
                         % [line["action"] for line in lines])
        self.assertEqual([line["rule"] for line in lines], ["host_not_allowed"] * 3)
        self.assertEqual([line for line in lines if line["action"] == "error"], [],
                         "a client that hung up was recorded as a proxy failure")


if __name__ == "__main__":
    unittest.main()
