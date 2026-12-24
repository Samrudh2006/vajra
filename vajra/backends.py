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
        for attempt in range(1, self.retries + 1):
            started = time.time()
            try:
                req = urllib.request.Request(
                    self.base_url + "/chat/completions", data=data, headers=headers
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                choice = body["choices"][0]
                text = choice["message"].get("content") or ""
                usage = body.get("usage") or {}
                return {
                    "text": text,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "seconds": round(time.time() - started, 3),
                    "attempts": attempt,
                }
            except urllib.error.HTTPError as exc:
                last = "HTTP %s: %s" % (exc.code, exc.read()[:300])
                if exc.code in (400, 401, 403, 404):
                    break  # configuration problem, retrying will not help
            except Exception as exc:  # connection reset, timeout, bad JSON
                last = "%s: %s" % (type(exc).__name__, exc)
            time.sleep(min(2 ** attempt, 8))
        raise BackendError("request failed after %d attempt(s): %s"
                           % (self.retries, last))

    def preflight(self):
        """One tiny request so a dead endpoint fails before a run starts."""
        out = self.chat([{"role": "user", "content": "reply with the word ok"}])
        return out["text"][:80]


def build_backend(spec):
    kind = spec.get("type", "openai_compat")
    if kind != "openai_compat":
        raise ValueError("unknown backend type: %r (supported: openai_compat)" % kind)
    return OpenAICompatBackend(
        base_url=spec["base_url"],
        model=spec.get("model", "local"),
        temperature=spec.get("temperature", 0.0),
        seed=spec.get("seed", 7),
        max_tokens=spec.get("max_tokens", 64),
        timeout=spec.get("timeout", 180),
        retries=spec.get("retries", 3),
        api_key=spec.get("api_key"),
    )
