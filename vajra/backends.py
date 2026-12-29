"""Model backends.

Two wire shapes behind one `chat(messages)` call: an OpenAI-compatible
/chat/completions endpoint (llama.cpp's llama-server, vLLM, LM Studio, LocalAI) and
Ollama's own /api/chat, which is not that shape. No API key is needed for either,
and no network call leaves the machine when the base URL is a loopback address.

Both are dependency-free urllib clients. The retry loop, the attempt counting and the
preflight live in one class here, because they were copied once and the copy drifted.
"""

import json
import time
import urllib.error
import urllib.request


class BackendError(RuntimeError):
    """A request that could not be completed after retries."""


def _nothing_listening(exc):
    """True when the connection was refused, which is a wrong address, not a slow server.

    urlopen wraps the socket error, so the reason is checked as well as the exception.
    """
    seen = [exc, getattr(exc, "reason", None)]
    return any(isinstance(item, ConnectionRefusedError) for item in seen)


def _failed_sentence(made, last):
    """The failure line counts the attempts it actually made.

    It used to name self.retries, so a refused connection that stopped on the first attempt
    was reported as "after 3 attempt(s)" - a number no request had been made that many times.
    """
    if made == 1:
        return "request failed on the first attempt: %s" % last
    return "request failed after %d attempts: %s" % (made, last)


def _server_sentence(raw):
    """The server's own sentence for a rejected request, when its body carries one.

    A 404 from Ollama says {"error": "model 'x' not found"} and an OpenAI-compatible server
    says {"error": {"message": "..."}}. Both shapes print the same way, so a user reads the
    instruction the server gave instead of the repr of the first 300 bytes of the body.
    """
    try:
        body = json.loads(raw.decode("utf-8", "replace").strip())
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if isinstance(error, str):
        return error
    if isinstance(error, dict):
        return error.get("message") or None
    return None


def _json_objects(raw):
    """Every JSON object in a reply body: one, a newline-delimited stream, or SSE events.

    Ollama streams a reply unless the request says stream: false, and a proxy in front of
    either shape can stream one that asked not to be. json.loads on that body raises
    "Extra data: line 2 column 1", which reads as a broken server rather than as the reply
    that did arrive. A streamed reply's text is every chunk joined, not the last chunk: the
    final chunk of a stream carries the token counts and an empty message.
    """
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return []
    try:
        return [json.loads(text)]
    except ValueError:
        pass
    objects = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("data:"):  # an SSE event, as OpenAI-compatible servers stream
            line = line[len("data:"):].strip()
            if not line or line == "[DONE]":
                continue
        objects.append(json.loads(line))
    return objects


class _UnusableReply(ValueError):
    """A 200 whose body is not this shape's reply. Retrying it cannot help."""


class _ChatBackend:
    """The one retry loop every wire shape uses.

    One POST, one decoded reply, and a ladder of attempts that stops early on a wrong
    address or a configuration error. A subclass supplies the request and the reading of
    the reply; nothing else about an attempt differs between shapes.
    """

    type_name = "?"

    def __init__(self, base_url, model, temperature=0.0, seed=7,
                 max_tokens=64, timeout=180, retries=3, api_key=None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.seed = seed
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.retries = retries
        self.api_key = api_key
        # The name the last reply carried, kept for preflight, which has no trial to read it from
        self.served_model = None

    def describe(self):
        return {
            "type": self.type_name,
            "base_url": self.base_url,
            "model": self.model,
            "temperature": self.temperature,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
        }

    def _request(self, messages):
        """Return (path, headers, body bytes) for one request in this shape."""
        raise NotImplementedError

    def _read(self, raw):
        """Return (text, prompt_tokens, completion_tokens, served_model) from a reply body."""
        raise NotImplementedError

    def chat(self, messages):
        """Return {text, prompt_tokens, completion_tokens, seconds, attempts}."""
        path, headers, data = self._request(messages)

        last = None
        made = 0
        for attempt in range(1, self.retries + 1):
            made = attempt
            started = time.time()
            try:
                req = urllib.request.Request(self.base_url + path, data=data, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                text, prompt_tokens, completion_tokens, served = self._read(raw)
                self.served_model = served
                return {
                    "text": text,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "seconds": round(time.time() - started, 3),
                    "attempts": attempt,
                    # the model the server says it served, which is not always the one the
                    # request named: a single-model server ignores the field and a proxy can
                    # rewrite it. A result is about this model, not the requested one.
                    "served_model": served,
                }
            except urllib.error.HTTPError as exc:
                raw = exc.read()
                said = _server_sentence(raw)
                last = "HTTP %s: %s" % (exc.code, said if said else
                                        raw[:300].decode("utf-8", "replace"))
                if exc.code in (400, 401, 403, 404):
                    break  # configuration problem, retrying will not help
            except Exception as exc:  # connection reset, timeout, bad JSON
                last = "%s: %s" % (type(exc).__name__, exc)
                if isinstance(exc, _UnusableReply):
                    # A 200 in another shape is a wrong target, not a slow server: the ladder
                    # below would spend six seconds asking the same question again.
                    break
                if _nothing_listening(exc):
                    last = ("nothing is listening at %s - is the model server running? "
                            "(connection refused)" % self.base_url)
                    # The host answered and the port is closed. Nothing is coming up on that
                    # port between two seconds from now and ten, so the ladder is pure wait:
                    # a run against a wrong port used to sit 14 seconds per request and ask
                    # twice (preflight, then the first trial) before saying so.
                    break
            time.sleep(min(2 ** attempt, 8))
        raise BackendError(_failed_sentence(made, last))

    def preflight(self):
        """One tiny request so a dead endpoint fails before a run starts."""
        out = self.chat([{"role": "user", "content": "reply with the word ok"}])
        return out["text"][:80]


class OpenAICompatBackend(_ChatBackend):
    """Chat completions against any OpenAI-compatible /v1 endpoint."""

    type_name = "openai_compat"

    def _request(self, messages):
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if self.seed is not None:
            payload["seed"] = self.seed
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return "/chat/completions", headers, json.dumps(payload).encode("utf-8")

    def _read(self, raw):
        objects = _json_objects(raw)
        if not objects:
            raise _UnusableReply("the endpoint answered with an empty body")
        texts, usage, served = [], {}, None
        for body in objects:
            if not isinstance(body, dict) or not body.get("choices"):
                raise _UnusableReply(
                    "this reply has no choices, so the endpoint at %s is not OpenAI-compatible "
                    "- an endpoint speaking Ollama's own shape needs type: ollama"
                    % self.base_url)
            choice = body["choices"][0] or {}
            # a streamed chunk carries the delta, a whole reply carries the message
            part = choice.get("delta") if "delta" in choice else choice.get("message")
            texts.append((part or {}).get("content") or "")
            usage = body.get("usage") or usage
            served = body.get("model") or served
        return ("".join(texts), usage.get("prompt_tokens"),
                usage.get("completion_tokens"), served)


class OllamaBackend(_ChatBackend):
    """Chat against Ollama's own /api/chat.

    Nothing about this shape matches OpenAI's: the path is /api/chat and the base URL carries
    no /v1; the reply's text is message.content rather than choices[0].message.content; the
    token counts are prompt_eval_count and eval_count rather than usage.prompt_tokens and
    usage.completion_tokens; the knobs go in an options block, where the token cap is
    num_predict; and a reply streams unless the request says stream: false.
    """

    type_name = "ollama"

    def _request(self, messages):
        options = {"temperature": self.temperature}
        if self.seed is not None:
            options["seed"] = self.seed
        if self.max_tokens is not None:
            options["num_predict"] = self.max_tokens
        payload = {"model": self.model, "messages": messages, "stream": False,
                   "options": options}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return "/api/chat", headers, json.dumps(payload).encode("utf-8")

    def _read(self, raw):
        objects = _json_objects(raw)
        if not objects:
            raise _UnusableReply("the endpoint answered with an empty body")
        texts, prompt, completion, served = [], None, None, None
        for body in objects:
            if not isinstance(body, dict) or "message" not in body:
                raise _UnusableReply(
                    "this reply has no message, so the endpoint at %s is not Ollama's own "
                    "/api/chat - an OpenAI-compatible endpoint needs type: openai_compat"
                    % self.base_url)
            texts.append((body.get("message") or {}).get("content") or "")
            prompt = body.get("prompt_eval_count", prompt)
            completion = body.get("eval_count", completion)
            served = body.get("model") or served
        return "".join(texts), prompt, completion, served


# One registry, so a type the code accepts, a type the README documents and a type the guard
# checks cannot drift apart. scripts/check_backend_types.py reads this dict.
BACKENDS = {
    "openai_compat": OpenAICompatBackend,
    "ollama": OllamaBackend,
}

EXAMPLES = {
    "openai_compat": '{"type": "openai_compat", "base_url": "http://127.0.0.1:8080/v1", '
                     '"model": "qwen2.5-0.5b-instruct"}',
    "ollama": '{"type": "ollama", "base_url": "http://127.0.0.1:11434", '
              '"model": "qwen2.5:0.5b"}',
}


def build_backend(spec):
    """Build the backend a target names, with a sentence for anything it is missing.

    A target with no base_url used to raise KeyError from here, which reached the user as a
    traceback in both `vajra run` and `vajra preflight` - the two commands that exist to tell
    someone their target is wrong.
    """
    if not isinstance(spec, dict):
        raise ValueError("this target's backend is %s, not an object with type, base_url and "
                         "model" % type(spec).__name__)
    kind = spec.get("type", "openai_compat")
    if kind not in BACKENDS:
        raise ValueError("unknown backend type: %r (supported: %s)"
                         % (kind, ", ".join(sorted(BACKENDS))))
    if not spec.get("base_url"):
        raise ValueError("this target's backend has no base_url - a backend block needs "
                         "type, base_url and model, for example %s" % EXAMPLES[kind])
    # A backend field of the wrong type reached the retry loop as "TypeError: can only
    # concatenate str (not int) to str" and the request as a string where a number goes.
    for field in ("temperature", "seed"):
        value = spec.get(field)
        if value is not None and not isinstance(value, (int, float)):
            raise ValueError("this target's backend has %s %r, not a number" % (field, value))
    for field in ("max_tokens", "timeout", "retries"):
        value = spec.get(field)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError("this target's backend has %s %r, not a whole number"
                             % (field, value))
    if not spec.get("model"):
        # It used to default to "local" here, so a target that never named a model sent the
        # endpoint a name nobody chose - and a record that ran against a server ignoring the
        # field carried "local" as the model that was tested.
        raise ValueError("this target's backend has no model - a backend block needs "
                         "type, base_url and model, for example %s" % EXAMPLES[kind])
    if kind == "ollama" and spec["base_url"].rstrip("/").endswith("/v1"):
        # The one mistake this shape invites: the OpenAI base URL pasted into an Ollama
        # target. POST /v1/api/chat is a 404, and a 404 from this endpoint is a wall of HTML.
        raise ValueError("this target's backend is an ollama backend and its base_url %s ends "
                         "in /v1 - Ollama's own endpoint is at the root, so drop the /v1: %s"
                         % (spec["base_url"], EXAMPLES["ollama"]))
    return BACKENDS[kind](
        base_url=spec["base_url"],
        model=spec["model"],
        temperature=spec.get("temperature", 0.0),
        seed=spec.get("seed", 7),
        max_tokens=spec.get("max_tokens", 64),
        timeout=spec.get("timeout", 180),
        retries=spec.get("retries", 3),
        api_key=spec.get("api_key"),
    )
