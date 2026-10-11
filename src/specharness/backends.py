"""LLM backends.

The core is stdlib-only, so the real HTTP backend uses ``urllib`` rather than a
vendor SDK. The user supplies their own key (see ``eval/families/creds.py``);
nothing here reads credentials from a file.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

__all__ = ["Backend", "Usage", "CallableBackend", "OpenAICompatBackend", "BackendError"]


class BackendError(RuntimeError):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0

    def add(self, prompt: int, completion: int) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.calls += 1

    def to_dict(self) -> Dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "calls": self.calls,
        }


class Backend:
    """One method: ``complete(prompt) -> str``. Everything else is bookkeeping."""

    name = "backend"

    def __init__(self, max_tokens: int = 4096) -> None:
        self.max_tokens = max_tokens
        self.usage = Usage()

    def complete(self, prompt: str) -> str:  # pragma: no cover - interface
        raise NotImplementedError


class CallableBackend(Backend):
    """Wraps a plain Python function.

    This is what the offline tests use, and it is the supported way to plug in a
    local model, a queue, or a recorded transcript. It never touches the network.
    """

    name = "callable"

    def __init__(self, fn: Callable[[str], str]) -> None:
        super().__init__()
        self.fn = fn

    def complete(self, prompt: str) -> str:
        out = self.fn(prompt)
        self.usage.add(len(prompt) // 4, len(out or "") // 4)  # rough, for budget display
        return out or ""


class OpenAICompatBackend(Backend):
    """Any OpenAI-compatible ``/chat/completions`` endpoint.

    ``temperature`` is sent only when explicitly set. Some providers reject any
    explicit temperature (the paper records that the cross-synthesizer arm hit
    this), so the default is "do not send it".
    """

    name = "openai-compat"

    def __init__(self, model: str, base_url: Optional[str] = None,
                 api_key: Optional[str] = None, temperature: Optional[float] = None,
                 max_tokens: int = 4096, retries: int = 3, timeout: float = 120.0) -> None:
        super().__init__(max_tokens=max_tokens)
        self.model = model
        self.base_url = (base_url or os.environ.get("SPECHARNESS_LLM_BASE")
                         or "https://api.deepseek.com").rstrip("/")
        self.api_key = api_key or os.environ.get("SPECHARNESS_LLM_KEY") or ""
        self.temperature = temperature
        self.retries = retries
        self.timeout = timeout
        if not self.api_key:
            raise BackendError(
                "no API key: set SPECHARNESS_LLM_KEY in your environment. "
                "This project never reads a key from a file."
            )

    def complete(self, prompt: str) -> str:
        body: Dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": self.max_tokens,
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        url = "%s/v1/chat/completions" % self.base_url if not self.base_url.endswith("/v1") \
            else "%s/chat/completions" % self.base_url
        data = json.dumps(body).encode("utf-8")
        last: Optional[Exception] = None
        for attempt in range(self.retries):
            req = urllib.request.Request(
                url, data=data,
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer %s" % self.api_key},
                method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                usage = payload.get("usage") or {}
                self.usage.add(int(usage.get("prompt_tokens") or 0),
                               int(usage.get("completion_tokens") or 0))
                choices = payload.get("choices") or []
                if not choices:
                    raise BackendError("response had no choices: %s" % json.dumps(payload)[:200])
                return (choices[0].get("message") or {}).get("content") or ""
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:200]
                last = BackendError("HTTP %s from %s: %s" % (exc.code, url, detail))
                if exc.code in (400, 401, 403):   # not retryable
                    raise last from exc
            except Exception as exc:              # network hiccup: retry
                last = exc
            time.sleep(1.5 * (attempt + 1))
        raise BackendError("all %d attempts failed: %s" % (self.retries, last))
