"""Model backends.

One dependency-free OpenAI-compatible chat client, so the same code talks to
llama.cpp's llama-server, Ollama, vLLM, LM Studio and LocalAI. No API key is
needed for any of them, and no network call leaves the machine when the base
URL is a loopback address.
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


class OpenAICompatBackend:
    """Chat completions against any OpenAI-compatible /v1 endpoint."""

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
            "type": "openai_compat",
            "base_url": self.base_url,
            "model": self.model,
            "temperature": self.temperature,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
        }

    def chat(self, messages):
        """Return {text, prompt_tokens, completion_tokens, seconds, attempts}."""
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if self.seed is not None:
            payload["seed"] = self.seed
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key

        last = None
        made = 0
        for attempt in range(1, self.retries + 1):
            made = attempt
            started = time.time()
            try:
                req = urllib.request.Request(
                    self.base_url + "/chat/completions", data=data, headers=headers
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                self.served_model = body.get("model")
                choice = body["choices"][0]
                text = choice["message"].get("content") or ""
                usage = body.get("usage") or {}
                return {
                    "text": text,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "seconds": round(time.time() - started, 3),
                    "attempts": attempt,
                    # the model the server says it served, which is not always the one the
                    # request named: a single-model server ignores the field and a proxy can
                    # rewrite it. A result is about this model, not the requested one.
                    "served_model": body.get("model"),
                }
            except urllib.error.HTTPError as exc:
                last = "HTTP %s: %s" % (exc.code, exc.read()[:300])
                if exc.code in (400, 401, 403, 404):
                    break  # configuration problem, retrying will not help
            except Exception as exc:  # connection reset, timeout, bad JSON
                last = "%s: %s" % (type(exc).__name__, exc)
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
    if kind != "openai_compat":
        raise ValueError("unknown backend type: %r (supported: openai_compat)" % kind)
    if not spec.get("base_url"):
        raise ValueError("this target's backend has no base_url - a backend block needs "
                         "type, base_url and model, for example "
                         "{\"type\": \"openai_compat\", \"base_url\": "
                         "\"http://127.0.0.1:8080/v1\", \"model\": \"qwen2.5-0.5b-instruct\"}")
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
                         "type, base_url and model, for example "
                         "{\"type\": \"openai_compat\", \"base_url\": "
                         "\"http://127.0.0.1:8080/v1\", \"model\": \"qwen2.5-0.5b-instruct\"}")
    return OpenAICompatBackend(
        base_url=spec["base_url"],
        model=spec["model"],
        temperature=spec.get("temperature", 0.0),
        seed=spec.get("seed", 7),
        max_tokens=spec.get("max_tokens", 64),
        timeout=spec.get("timeout", 180),
        retries=spec.get("retries", 3),
        api_key=spec.get("api_key"),
    )
