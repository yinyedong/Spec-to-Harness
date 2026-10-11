"""Model backends for the harness A/B evaluation driver.

Abstraction: a backend answers a *prompt string* with a raw response string.
Any real LLM (OpenAI-compatible chat API, local model, DSH-hosted agent) can be
plugged in later on a networked machine by implementing `respond(prompt) -> str`.
Everything is deterministic when a seed is provided.

MOCK BACKENDS ARE CALIBRATIONS, NOT RESULTS. They exist only to (a) exercise
the whole harness x backend x verifier pipeline offline, (b) give the distiller
a trajectory-log format to consume, and (c) be swapped for a real LLM backend
with zero changes elsewhere. Their accuracy numbers must never be quoted as
model measurements.
"""

from __future__ import annotations

import random
from typing import Dict, List


class Backend:
    name = "abstract"

    def respond(self, prompt: str, rng: random.Random) -> str:
        raise NotImplementedError


# --------------------------------------------------------------------------
# Mock backend with a tunable degradation schedule per (op, tier).
# --------------------------------------------------------------------------

# Archetype curves (arbitrary but qualitatively follow the OOLONG / graphwalks
# observation that accuracy declines as the same logic is pushed to longer
# contexts):
#   oracle          : perfect everywhere (pipeline correctness check)
#   length_decay    : high on short, dropping on medium/long
#   format_fragile  : additionally emits non-conforming final lines
#   weak            : low accuracy everywhere (ceiling sanity check)
MOCK_CURVES = {
    "oracle": {
        "bfs": {"short": 1.0, "medium": 1.0, "long": 1.0},
        "parents": {"short": 1.0, "medium": 1.0, "long": 1.0},
    },
    "length_decay": {
        "bfs": {"short": 0.95, "medium": 0.75, "long": 0.5},
        "parents": {"short": 0.98, "medium": 0.88, "long": 0.7},
    },
    "format_fragile": {
        "bfs": {"short": 0.85, "medium": 0.6, "long": 0.35},
        "parents": {"short": 0.9, "medium": 0.72, "long": 0.5},
    },
    "weak": {
        "bfs": {"short": 0.45, "medium": 0.3, "long": 0.15},
        "parents": {"short": 0.5, "medium": 0.35, "long": 0.2},
    },
}
FORMAT_FAIL_PROB = {  # per tier, prob that a *correct-content* answer is
    "short": 0.05,   # emitted with a malformed final line
    "medium": 0.12,
    "long": 0.25,
}


class MockBackend(Backend):
    def __init__(self, curve: str = "length_decay", name: str | None = None):
        self.curve = curve
        self.name = name or f"mock-{curve}"
        self.table = MOCK_CURVES[curve]

    def _p_correct(self, op: str, tier: str) -> float:
        return self.table[op][tier]

    def respond(self, prompt: str, rng: random.Random,
                meta: Dict | None = None) -> str:
        """meta must carry {problem_type, tier, answer:[...]}; only used by mocks."""
        meta = meta or {}
        op = meta.get("problem_type", "bfs")
        tier = meta.get("scale_budget", "short")
        truth: List[str] = meta.get("answer", [])
        p_corr = self._p_correct(op, tier)
        # format failure applies on top of correctness
        p_format_fail = FORMAT_FAIL_PROB[tier]
        if self.curve == "oracle":
            return _fmt_answer(truth)

        correct = rng.random() < p_corr
        if rng.random() < p_format_fail:
            # model "knows" the answer but the harness must fix formatting
            return _fmt_answer(truth, malformed=True)
        if correct:
            return _fmt_answer(truth)
        # wrong: partial overlap (recall < 1)
        if not truth:
            # empty truth has no wrong distinct answer; emit empty (scores 1)
            return _fmt_answer([])
        k = max(1, min(len(truth) // 2, len(truth) - 1))
        wrong = rng.sample(truth, k) if k > 0 else []
        if rng.random() < 0.3:  # sometimes an empty/wrong-extra answer
            wrong = []
        return _fmt_answer(wrong)


def _fmt_answer(nodes: List[str], malformed: bool = False) -> str:
    if malformed:
        # The model "knows" the answer but does not respect the required final
        # line format: the bracket list appears mid-text. A format_guard-style
        # harness can rescue this; a vanilla harness scores 0 on it.
        body = ", ".join(nodes) if nodes else ""
        return (f"I worked through the operation. The resulting nodes are "
                f"[{body}]. See my reasoning above for how I got there.")
    body = ", ".join(nodes) if nodes else ""
    return f"Final Answer: [{body}]"


# --------------------------------------------------------------------------
# Real LLM backend (OpenAI-compatible chat completions via std-lib urllib).
# Requires outbound network + the key in `creds.load_deepseek_key()`.
# --------------------------------------------------------------------------

class DeepSeekBackend(Backend):
    """Drop-in real backend for experiments; OpenAI-compatible HTTP.

    Reads the API key from the ``SPECHARNESS_LLM_KEY`` environment variable (see
    creds.py); no key is ever read from a file inside this repository. Tracks
    token usage in `self.usage` for cost reports.
    """

    def __init__(self, model: str = "deepseek-chat",
                 temperature: float = 0.0, max_tokens: int = 4096,
                 retries: int | None = None):
        import os as _os
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        # 长实验里一次瞬时闪断曾**两次**打断 50 实例评测并丢掉全部进度（WinError 10060）。
        # 重试预算改为可调，默认 6 次、指数退避封顶 30s（可用 DSH_LLM_RETRIES 覆盖）。
        self.retries = (retries if retries is not None
                        else int(_os.environ.get("DSH_LLM_RETRIES", "6")))
        self.name = f"deepseek:{model}"
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}

    def respond(self, prompt: str, rng: random.Random,
                meta: Dict | None = None) -> str:
        import http.client
        import json
        import time
        import urllib.error
        import urllib.request

        from .creds import base_url, load_deepseek_key

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        # Transient-failure classes seen in practice, all of which must RETRY rather than
        # kill a long experiment:
        #   URLError/OSError            -- connection reset / timeout
        #   http.client.HTTPException   -- including IncompleteRead from a truncated
        #                                  chunked response; NOT an OSError subclass, so a
        #                                  network-only retry tuple misses it and one
        #                                  mid-stream truncation aborts the whole run
        #                                  (this actually happened during G1)
        #   json.JSONDecodeError        -- truncated body that still looks like a response
        RETRYABLE = (urllib.error.URLError, OSError, http.client.HTTPException,
                     json.JSONDecodeError)
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                req = urllib.request.Request(
                    base_url() + "/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": "Bearer " + load_deepseek_key(),
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=300) as resp:
                    body = resp.read()
                data = json.loads(body.decode("utf-8"))
                self.usage["calls"] += 1
                u = data.get("usage") or {}
                self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
                self.usage["completion_tokens"] += u.get("completion_tokens", 0)
                try:
                    return data["choices"][0]["message"]["content"] or ""
                except (KeyError, IndexError):
                    raise RuntimeError(
                        f"unexpected DeepSeek response: {str(data)[:300]}")
            except RETRYABLE as e:  # transient network / truncation
                last_err = e
                self.usage["retries"] = self.usage.get("retries", 0) + 1
                time.sleep(min(2 ** attempt, 30))
        raise RuntimeError(f"DeepSeek request failed after {self.retries} tries: {last_err}")


class OpenAICompatBackend(Backend):
    """Any OpenAI-compatible /chat/completions endpoint.

    为什么有这个类：gap #3 需要**跨模型的外部效度**。把后端做成通用的，
    就能用**一把免费额度的 key**把整套冻结的 harness 对比变成"换模型复现"，
    而**不必改动任何实验代码**。

    配置（显式参数优先，否则读环境变量）：
        DSH_ALT_BASE   形如 https://api.groq.com/openai/v1
        DSH_ALT_KEY    该服务商的 key
        DSH_ALT_MODEL  形如 llama-3.3-70b-versatile / gemini-2.0-flash

    常见免费/低价 OpenAI 兼容端点（仅供登记，未逐一验证）：
        Groq        https://api.groq.com/openai/v1
        Google AI   https://generativelanguage.googleapis.com/v1beta/openai/
        OpenRouter  https://openrouter.ai/api/v1
        Mistral     https://api.mistral.ai/v1
        Cerebras    https://api.cerebras.ai/v1

    **绝不打印 key。**
    """

    def __init__(self, model: str | None = None, base: str | None = None,
                 key: str | None = None, temperature: float | None = None,
                 max_tokens: int = 4096, retries: int | None = None):
        import os
        self.model = model or os.environ.get("DSH_ALT_MODEL", "")
        self.base = (base or os.environ.get("DSH_ALT_BASE", "")).rstrip("/")
        self.key = key or os.environ.get("DSH_ALT_KEY", "")
        if not (self.model and self.base and self.key):
            raise ValueError(
                "OpenAICompatBackend 需要 base/model/key（参数或 DSH_ALT_BASE/"
                "DSH_ALT_KEY/DSH_ALT_MODEL 环境变量）")
        # 默认 None = **不发送 temperature**（用服务端默认）。
        # 拼成 0.0 会让只接受 temperature=1 的模型（实测 kimi-k3）全部 400。
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.retries = (retries if retries is not None
                        else int(os.environ.get("DSH_LLM_RETRIES", "6")))
        self.name = "oaicompat:%s" % self.model
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}

    def respond(self, prompt: str, rng: random.Random,
                meta: Dict | None = None) -> str:
        import http.client
        import json
        import time
        import urllib.error
        import urllib.request

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": self.max_tokens,
        }
        # temperature 只在**显式给出**时才发送。
        # 原因：部分模型（实测 Moonshot `kimi-k3`）**只接受 temperature=1**，
        # 任何显式取值都返回 400 `invalid temperature: only 1 is allowed for this model`。
        # 传 None 表示"用服务端默认值"，这也是唯一能与这类模型对话的方式。
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        RETRYABLE = (urllib.error.URLError, OSError, http.client.HTTPException,
                     json.JSONDecodeError)
        last_err: Exception | None = None
        for attempt in range(self.retries):
            try:
                req = urllib.request.Request(
                    self.base + "/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json",
                             "Authorization": "Bearer " + self.key},
                    method="POST")
                with urllib.request.urlopen(req, timeout=300) as resp:
                    body = resp.read()
                data = json.loads(body.decode("utf-8"))
                self.usage["calls"] += 1
                u = data.get("usage") or {}
                self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
                self.usage["completion_tokens"] += u.get("completion_tokens", 0)
                try:
                    return data["choices"][0]["message"]["content"] or ""
                except (KeyError, IndexError):
                    raise RuntimeError(
                        "unexpected response from %s: %s" % (self.name, str(data)[:300]))
            except urllib.error.HTTPError as e:
                # 4xx（除 429）是**请求本身有问题**，重试无意义且会掩盖真实原因：
                # 必须立刻抛出并带上响应体 —— 曾因丢失 body 多花一轮诊断
                # （`kimi-k3` 的只接受 temperature=1 就是这么找出来的）。
                if e.code != 429 and 400 <= e.code < 500:
                    try:
                        detail = e.read().decode("utf-8", "replace")[:400]
                    except Exception:  # noqa: BLE001
                        detail = "<body unreadable>"
                    raise RuntimeError("%s HTTP %d (not retryable): %s"
                                       % (self.name, e.code, detail)) from e
                last_err = e
                self.usage["retries"] = self.usage.get("retries", 0) + 1
                time.sleep(min(2 ** attempt, 30))
            except RETRYABLE as e:
                last_err = e
                self.usage["retries"] = self.usage.get("retries", 0) + 1
                time.sleep(min(2 ** attempt, 30))
        raise RuntimeError("%s request failed after retries: %s" % (self.name, last_err))
