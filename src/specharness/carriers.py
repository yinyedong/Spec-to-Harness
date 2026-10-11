"""Carriers: the two forms a harness can take.

A carrier knows how to (1) ask a synthesizer model for a harness in its form,
(2) decide whether what came back is usable, and (3) run it on one task input.

The two forms are the paper's central design choice, and they fail in opposite
ways -- prompt-state degrades gracefully and costs model calls, code-state is
exact and near-free but fails *silently*. The runtime guard in ``guard.py``
exists because of the second.

* ``PromptStateCarrier`` -- a declarative program: an ``output_contract`` plus up
  to four ordered ``stages``, each a self-contained prompt template. Slots
  ``{input}``, ``{s1}``... are substituted literally. No control flow.
* ``CodeStateCarrier`` -- ``solve(task_input: str) -> str``, with exactly one
  model primitive ``llm(prompt) -> str`` and a stdlib whitelist. Runs in
  ``sandbox.py``.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from . import prompts
from .backends import Backend
from .sandbox import Sandbox
from .spec import HarnessSpec

__all__ = ["Carrier", "ParseResult", "PromptStateCarrier", "CodeStateCarrier",
           "MAX_STAGES", "get_carrier", "CARRIERS"]

MAX_STAGES = 4
MAX_TEMPLATE_CHARS = 8000
_SLOT_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_STAGE_REF_RE = re.compile(r"\{s(\d+)\}")

# The variables DSH's prompt interpolator actually registers. Confirmed from the
# host's own error text:
#
#   unknown prompt variable "{{input}}" in section "deployment:persona-prefix";
#   registered variables: provider, model, cwd
#
# TWO consequences, and the second is the one that bit us:
#
#   1. Only DOUBLE braces are interpolated. `{{name}}` with a name outside this
#      set is a HARD ERROR that aborts the turn.
#   2. Single braces are left alone. `{input}` is inert text as far as DSH is
#      concerned -- which is why the pre-existing `mh-trained` preset, whose
#      persona contains `{input}` and `{"reasoning": ...}`, works fine.
#
# So the danger is not single braces; it is mentioning `{{...}}` for a variable
# that does not exist. `{input}` is harmless but meaningless in a persona, so
# `as_artifact` removes it rather than relying on that.
DSH_VARIABLES = ("provider", "model", "cwd")
_DSH_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


class BraceError(ValueError):
    """Raised when a rendered artifact would abort DSH's prompt interpolation."""


def illegal_braces(text: str) -> List[str]:
    """Return ``{{name}}`` references to variables DSH does not register.

    Single-brace tokens are **not** reported: DSH does not interpolate them, so
    they are inert text rather than errors. An earlier version of this function
    had it exactly backwards.
    """
    bad = []
    for m in _DSH_VAR_RE.finditer(text or ""):
        if m.group(1) not in DSH_VARIABLES:
            bad.append(m.group(0))
    return bad


def guard_braces(text: str, where: str = "persona") -> None:
    """Refuse to emit a persona that would abort the turn at render time.

    The failure this prevents is loud but late: DSH raises
    ``unknown prompt variable`` when the preset is used, so the user only finds
    out after selecting it.
    """
    bad = illegal_braces(text)
    if bad:
        raise BraceError(
            "%s references %d prompt variable(s) DSH does not register: %s. "
            "The registered variables are: %s. DSH interpolates {{...}} and aborts on "
            "an unknown name. Note that single-brace text such as {input} is NOT "
            "interpolated and is safe, but is meaningless in a persona -- the "
            "user's message is the input, so drop the slot instead."
            % (where, len(bad), ", ".join(sorted(set(bad))),
               ", ".join(DSH_VARIABLES)))


class ParseResult:
    """Outcome of turning a raw model response into a usable harness."""

    __slots__ = ("ok", "value", "error", "raw")

    def __init__(self, ok: bool, value: Any = None, error: str = "", raw: str = "") -> None:
        self.ok = ok
        self.value = value
        self.error = error
        self.raw = raw

    def __repr__(self) -> str:
        return "ParseResult(ok=%s%s)" % (self.ok, ", err=%r" % self.error[:70] if self.error else "")


def _strip_fences(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    return t


def _first_json_object(text: str) -> Optional[str]:
    i, j = text.find("{"), text.rfind("}")
    return text[i:j + 1] if i != -1 and j > i else None


class Carrier:
    """Interface every carrier implements."""

    skill = "base"
    form = "agent-harness"          # written into the DSH essence

    def meta_instruction(self, principles: bool = True, lang: str = "en") -> str:
        return prompts.meta(self.skill, principles=principles, lang=lang)

    def synthesizer_prompt(self, spec: HarnessSpec, principles: bool = True,
                           lang: str = "en") -> str:
        """Meta-instruction followed by the task specification.

        The specification is the ONLY task-specific part, and it contains no
        answers -- that is what makes synthesis zero-shot.
        """
        return self.meta_instruction(principles=principles, lang=lang) + spec.render_spec_text()

    def parse(self, raw: str) -> ParseResult:  # pragma: no cover - interface
        raise NotImplementedError

    def execute(self, value: Any, task_input: str, backend: Backend
                ) -> Tuple[str, int]:
        raise NotImplementedError

    def fingerprint(self, value: Any) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    def as_artifact(self, value: Any) -> str:  # pragma: no cover - interface
        """The text that goes into a preset (persona template / source file)."""
        raise NotImplementedError


# ---------------------------------------------------------------------------
# prompt-state
# ---------------------------------------------------------------------------
class PromptStateCarrier(Carrier):
    skill = "prompt-state"
    form = "agent-harness"

    def parse(self, raw: str) -> ParseResult:
        text = _strip_fences(raw)
        blob = _first_json_object(text)
        if blob is None:
            return ParseResult(False, error="no JSON object found in the response", raw=raw)
        try:
            prog = json.loads(blob)
        except json.JSONDecodeError as exc:
            return ParseResult(False, error="invalid JSON: %s" % exc, raw=raw)
        if not isinstance(prog, dict):
            return ParseResult(False, error="top level is not an object", raw=raw)

        contract = prog.get("output_contract")
        stages = prog.get("stages")
        if not isinstance(contract, str) or not contract.strip():
            return ParseResult(False, error="missing or empty 'output_contract'", raw=raw)
        if not isinstance(stages, list) or not stages:
            return ParseResult(False, error="'stages' must be a non-empty list", raw=raw)
        if len(stages) > MAX_STAGES:
            return ParseResult(False, error="%d stages exceeds the maximum of %d"
                               % (len(stages), MAX_STAGES), raw=raw)

        clean: List[Dict[str, str]] = []
        allowed_slots = {"input"} | {"s%d" % (i + 1) for i in range(len(stages))}
        for i, st in enumerate(stages, 1):
            if not isinstance(st, dict):
                return ParseResult(False, error="stage %d is not an object" % i, raw=raw)
            tpl = st.get("template")
            if not isinstance(tpl, str) or not tpl.strip():
                return ParseResult(False, error="stage %d has no template" % i, raw=raw)
            if len(tpl) > MAX_TEMPLATE_CHARS:
                return ParseResult(False, error="stage %d template is too long" % i, raw=raw)
            for slot in _SLOT_RE.findall(tpl):
                if slot not in allowed_slots:
                    return ParseResult(
                        False,
                        error="stage %d references slot {%s}; only {input} and earlier "
                              "stage outputs are available" % (i, slot), raw=raw)
            clean.append({"name": str(st.get("name") or "stage%d" % i), "template": tpl})

        return ParseResult(True, {"output_contract": contract.strip(), "stages": clean}, raw=raw)

    def fingerprint(self, value: Any) -> str:
        return json.dumps(value, sort_keys=True, ensure_ascii=False)

    def render(self, value: Any, task_input: str) -> List[str]:
        """Substitute slots stage by stage. Returns each stage's filled prompt."""
        outs: List[str] = []
        for i, stage in enumerate(value["stages"]):
            filled = stage["template"].replace("{input}", task_input)
            for k, prev in enumerate(outs, 1):
                filled = filled.replace("{s%d}" % k, prev)
            outs.append(filled)
        return outs

    def execute(self, value: Any, task_input: str, backend: Backend) -> Tuple[str, int]:
        """Run every stage in order; the last stage's output is the answer."""
        calls = 0
        previous: List[str] = []
        out = ""
        for stage in value["stages"]:
            filled = stage["template"].replace("{input}", task_input)
            for k, prev in enumerate(previous, 1):
                filled = filled.replace("{s%d}" % k, prev)
            out = backend.complete(filled)
            calls += 1
            previous.append(out)
        return out, calls

    def as_artifact(self, value: Any) -> str:
        """A single prompt template for a preset's persona ``prefix``.

        Two things happen here that are not cosmetic.

        **1. Harness-internal slots are removed.** ``{input}`` and ``{sN}`` are
        resolved by our own ``Runtime`` when the harness runs under us. In a
        persona there is nothing to resolve them with: the user's message *is*
        the input, delivered as a user turn rather than interpolated into the
        prefix. ``{input}`` becomes the prose "the user's request"; ``{sN}``
        becomes a reference to the earlier step.

        Spelling these ``{{input}}`` would be worse, not better. DSH registers
        only ``provider``, ``model`` and ``cwd``, so ``{{input}}`` aborts the turn
        with ``unknown prompt variable``. Single braces are not interpolated at
        all, so the fixed form is simply to stop emitting either.

        **2. A surviving ``{{name}}`` outside the registered set is refused**
        rather than shipped.
        """
        parts = ["You are running a synthesized prompt-state harness.",
                 "Output contract: %s" % value["output_contract"], ""]
        for i, stage in enumerate(value["stages"], 1):
            tpl = stage["template"].replace("{input}", "the user's request")
            tpl = _STAGE_REF_RE.sub(
                lambda m: "(the output of step %s above)" % m.group(1), tpl)
            parts.append("--- stage %d: %s ---" % (i, stage["name"]))
            parts.append(tpl)
            parts.append("")
        text = "\n".join(parts).strip()
        guard_braces(text)
        return text


# ---------------------------------------------------------------------------
# code-state
# ---------------------------------------------------------------------------
class CodeStateCarrier(Carrier):
    skill = "code-state"
    form = "agent-harness"

    MAX_SOURCE_CHARS = 20000

    def parse(self, raw: str) -> ParseResult:
        text = _strip_fences(raw)
        if not text.strip():
            return ParseResult(False, error="empty response", raw=raw)
        if len(text) > self.MAX_SOURCE_CHARS:
            return ParseResult(False, error="source exceeds %d chars" % self.MAX_SOURCE_CHARS,
                               raw=raw)
        # Compile here so a syntactically broken candidate never reaches the
        # sandbox as a "valid" candidate that then scores zero for the wrong reason.
        try:
            compile(text, "<candidate>", "exec")
        except SyntaxError as exc:
            return ParseResult(False, error="SyntaxError: %s" % exc, raw=raw)
        if "def solve" not in text:
            return ParseResult(False, error="no `def solve` found", raw=raw)
        return ParseResult(True, text, raw=raw)

    def fingerprint(self, value: Any) -> str:
        # Whitespace- and comment-insensitive: two candidates that differ only in
        # formatting are the same idea, and the paper's diversity diagnostic
        # depends on that being true.
        src = re.sub(r"#.*", "", value)
        src = re.sub(r"\s+", " ", src)
        return src.strip()

    def execute(self, value: Any, task_input: str, backend: Backend) -> Tuple[str, int]:
        box = Sandbox(llm=backend.complete)
        res = box.run(value, task_input)
        if not res.ok:
            raise RuntimeError("harness execution failed: %s" % res.error)
        return res.output, res.llm_calls

    def as_artifact(self, value: Any) -> str:
        return value


CARRIERS = {"prompt-state": PromptStateCarrier, "code-state": CodeStateCarrier}


def get_carrier(name: str) -> Carrier:
    key = (name or "").strip().lower()
    if key not in CARRIERS:
        raise ValueError("unknown carrier %r; choose one of: %s"
                         % (name, ", ".join(sorted(CARRIERS))))
    return CARRIERS[key]()
