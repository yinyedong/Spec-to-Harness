"""Execution sandbox for the code-state carrier.

A code-state harness is a Python program that the model wrote and that we then
run. That is the whole point of the carrier -- and also the reason it needs a
containment boundary that does not depend on the model behaving.

The boundary is deliberately blunt and easy to audit:

* **Imports are restricted to a whitelist.** Nothing else resolves. A harness
  that wants ``os`` cannot have it, so it cannot read the environment, the
  filesystem, or spawn anything.
* **Builtins are pruned.** ``open``, ``exec``, ``eval``, ``compile``, ``__import__``
  and friends are removed from the namespace the harness sees.
* **One primitive is injected**: ``llm(prompt) -> str``, with its own call budget.
* **Wall-clock timeout** on the whole ``solve()`` call.
* **Output size cap**, because a runaway loop that builds strings will otherwise
  consume memory before the timeout fires.

What this is NOT
----------------
This is not a security boundary against a determined attacker. It is a
correctness and blast-radius boundary against a *model that made a mistake*.
Anyone running untrusted code should put it in a real process/container
isolation layer. Saying so is part of the product, not a disclaimer bolted on.
"""

from __future__ import annotations

import builtins
import io as _io
import json
import re
import signal
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = ["ExecutionResult", "Sandbox", "ALLOWED_MODULES", "MAX_OUTPUT_CHARS"]

ALLOWED_MODULES = ("re", "json", "math", "collections", "itertools", "functools", "string")

MAX_OUTPUT_CHARS = 1_000_000
DEFAULT_TIMEOUT = 20.0

# Builtins the harness may use. Everything else is removed, which is what makes
# `open` / `exec` / `__import__` unavailable rather than merely discouraged.
SAFE_BUILTINS = (
    "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float",
    "format", "frozenset", "int", "isinstance", "issubclass", "iter", "len", "list",
    "map", "max", "min", "next", "pow", "range", "repr", "reversed", "round", "set",
    "slice", "sorted", "str", "sum", "tuple", "type", "zip",
    "True", "False", "None", "Exception", "ValueError", "TypeError", "KeyError",
    "IndexError", "StopIteration", "ZeroDivisionError", "ArithmeticError",
    "AttributeError", "RuntimeError", "AssertionError", "NotImplementedError",
    "print", "ord", "chr", "hash", "callable", "getattr", "setattr", "hasattr",
)


class _Timeout(Exception):
    pass


class ExecutionResult:
    __slots__ = ("ok", "output", "error", "seconds", "llm_calls", "truncated")

    def __init__(self, ok: bool, output: str = "", error: str = "",
                 seconds: float = 0.0, llm_calls: int = 0, truncated: bool = False) -> None:
        self.ok = ok
        self.output = output
        self.error = error
        self.seconds = seconds
        self.llm_calls = llm_calls
        self.truncated = truncated

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "output": self.output[:400], "error": self.error[:400],
                "seconds": round(self.seconds, 3), "llm_calls": self.llm_calls,
                "truncated": self.truncated}

    def __repr__(self) -> str:
        return "ExecutionResult(ok=%s, llm_calls=%d, seconds=%.2f%s)" % (
            self.ok, self.llm_calls, self.seconds,
            ", err=%r" % self.error[:60] if self.error else "")


def _safe_import(name: str, globals=None, locals=None, fromlist=(), level=0):
    root = (name or "").split(".")[0]
    if root not in ALLOWED_MODULES:
        raise ImportError(
            "import of %r is not allowed in a code-state harness; allowed modules: %s"
            % (root, ", ".join(ALLOWED_MODULES))
        )
    return builtins.__import__(name, globals, locals, fromlist, level)


class Sandbox:
    """Compiles and runs one code-state harness."""

    def __init__(self, llm: Callable[[str], str], timeout: float = DEFAULT_TIMEOUT,
                 max_llm_calls: int = 64, max_output_chars: int = MAX_OUTPUT_CHARS) -> None:
        self.llm = llm
        self.timeout = timeout
        self.max_llm_calls = max_llm_calls
        self.max_output_chars = max_output_chars
        self._calls = 0

    # -- the injected primitive --------------------------------------------
    def _llm(self, prompt: str) -> str:
        self._calls += 1
        if self._calls > self.max_llm_calls:
            raise RuntimeError("llm() call budget exceeded (%d)" % self.max_llm_calls)
        if not isinstance(prompt, str):
            raise TypeError("llm() takes a string prompt")
        return self.llm(prompt)

    # -- namespace ---------------------------------------------------------
    def _namespace(self) -> Dict[str, Any]:
        safe = {name: getattr(builtins, name) for name in SAFE_BUILTINS
                if hasattr(builtins, name)}
        safe["__import__"] = _safe_import
        safe["llm"] = self._llm
        return {"__builtins__": safe, "__name__": "harness"}

    def run(self, source: str, task_input: str) -> ExecutionResult:
        """Compile ``source``, find ``solve``, run it on ``task_input``."""
        self._calls = 0
        t0 = time.time()
        ns = self._namespace()
        try:
            code = compile(source, "<harness>", "exec")
            exec(code, ns)  # noqa: S102 - the point of this carrier
        except SyntaxError as exc:
            return ExecutionResult(False, error="SyntaxError: %s" % exc, seconds=time.time() - t0)
        except ImportError as exc:
            return ExecutionResult(False, error=str(exc), seconds=time.time() - t0)
        except Exception as exc:
            return ExecutionResult(False, error="%s: %s" % (type(exc).__name__, exc),
                                   seconds=time.time() - t0)

        solve = ns.get("solve")
        if not callable(solve):
            return ExecutionResult(False, error="harness does not define solve(task_input)",
                                   seconds=time.time() - t0)

        box: Dict[str, Any] = {}

        def target():
            try:
                box["out"] = solve(task_input)
            except BaseException as exc:  # noqa: BLE001 - reported, not swallowed
                box["err"] = "%s: %s" % (type(exc).__name__, exc)

        th = threading.Thread(target=target, daemon=True)
        th.start()
        th.join(self.timeout)
        elapsed = time.time() - t0
        if th.is_alive():
            # We cannot kill a thread; the daemon flag means it dies with the
            # process. The call is abandoned and reported as a timeout.
            return ExecutionResult(False, error="timeout after %.1fs" % self.timeout,
                                   seconds=elapsed, llm_calls=self._calls)
        if "err" in box:
            return ExecutionResult(False, error=box["err"], seconds=elapsed,
                                   llm_calls=self._calls)
        out = box.get("out")
        if out is None:
            return ExecutionResult(False, error="solve() returned None", seconds=elapsed,
                                   llm_calls=self._calls)
        text = out if isinstance(out, str) else str(out)
        truncated = len(text) > self.max_output_chars
        return ExecutionResult(True, output=text[:self.max_output_chars], seconds=elapsed,
                               llm_calls=self._calls, truncated=truncated)
