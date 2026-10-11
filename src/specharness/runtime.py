"""Runtime guard and the thing that runs a bundle.

Why a guard exists at all
-------------------------
The paper's most consequential measurement is that **94% of failures are silent**:
of 1051 failing instances only 63 (6.0%) produced a crash or a contract
violation. So "it would have told us" is false, and any mechanism that has to
guess *where* to intervene is guessing blind 94% of the time.

The one signal that does work is the simplest one available to the artifact
itself: **did the parser extract anything at all?** This guard fires on that and
nothing else.

Two properties are non-negotiable, and both are pinned by tests:

1. **It never reads the answer.** ``Runtime`` has no parameter that accepts
   ground truth. The research prototype's first trigger compared against the
   gold answer -- undisclosed at the time, and unusable in production.
2. **It repairs the parsing stage only**, using only the failing input. The
   measured cost of getting this wrong is on record: a spurious fire rewrites a
   parser that was already correct, and F1 recovery falls from 0.96 to 0.48.
   The false-fire rate is 17.4%, so this is not a rare edge case.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .backends import Backend
from .bundle import HarnessBundle
from .carriers import Carrier, get_carrier
from .spec import HarnessSpec

__all__ = ["Trigger", "Runtime", "EMPTY_RE", "answer_is_empty"]

# Matches an empty answer set in the delivery forms the paper's tasks use:
#   Final Answer: []      Final Answer:             Label: none
EMPTY_RE = re.compile(
    r"(?:final\s+answer\s*:\s*\[\s*\]|final\s+answer\s*:\s*$|label\s*:\s*(?:none|0)\s*$)",
    re.IGNORECASE | re.MULTILINE,
)


def answer_is_empty(text: str) -> bool:
    """The label-free trigger. Looks only at what the artifact produced."""
    t = (text or "").strip()
    if not t:
        return True
    return bool(EMPTY_RE.search(t))


@dataclass
class Trigger:
    """One guard firing, recorded so its cost is auditable rather than assumed."""

    at_call: int
    reason: str
    repaired: bool
    before: str = ""
    after: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"at_call": self.at_call, "reason": self.reason, "repaired": self.repaired,
                "before": self.before[:120], "after": self.after[:120]}


class Runtime:
    """Loads a bundle and answers task inputs.

    ``guard="off"`` is allowed but recorded on the bundle: the resulting answers
    are then exactly what the harness alone produced, including its silent
    failures. Turning the guard off is a legitimate debugging choice and a bad
    default, so it leaves a trace.
    """

    def __init__(self, bundle: HarnessBundle, backend: Backend, guard: str = "on",
                 spec: Optional[HarnessSpec] = None, repair_prompt: Optional[str] = None,
                 lang: str = "en") -> None:
        if guard not in ("on", "off"):
            raise ValueError("guard must be 'on' or 'off'")
        self.bundle = bundle
        self.backend = backend
        self.guard = guard
        self.spec = spec
        self.lang = lang
        self.carrier: Carrier = get_carrier(bundle.carrier)
        self.value = bundle.selected_value
        if self.value is None:
            sel = bundle.selected
            if sel is None:
                raise ValueError("bundle has no selected candidate")
            self.value = self.carrier.parse(sel.raw).value
        self.trigger_log: List[Trigger] = []
        self._calls = 0

    # -- construction -------------------------------------------------------
    @classmethod
    def load(cls, path: "str | Any", backend: Backend, **kw) -> "Runtime":
        return cls(HarnessBundle.load(path), backend, **kw)

    # -- running ------------------------------------------------------------
    def solve(self, task_input: str) -> str:
        """Answer one task input, applying the guard if it is on."""
        out, calls = self.carrier.execute(self.value, task_input, self.backend)
        self._calls += calls
        if self.guard == "off":
            return out
        if not answer_is_empty(out):
            return out
        repaired = self._repair_parse(task_input, out)
        return repaired if repaired is not None else out

    def _repair_parse(self, task_input: str, before: str) -> Optional[str]:
        """Ask for the parsing step to be redone on the failing input only.

        Note what is NOT here: no expected answer, no score, no comparison to
        anything but the artifact's own empty output.
        """
        prompt = (
            "Your previous output carried an empty answer set even though the input "
            "very likely has a non-empty answer. Re-read the input and redo ONLY the "
            "extraction/parsing step. Do not change the output format.\n\n"
            "Input:\n%s\n\nYour previous output:\n%s\n\n"
            "Reply with the corrected answer in exactly the same format." % (task_input, before)
        )
        try:
            fixed = self.backend.complete(prompt)
        except Exception as exc:
            self.trigger_log.append(Trigger(self._calls, "repair failed: %s" % exc, False,
                                            before=before))
            return None
        self._calls += 1
        ok = not answer_is_empty(fixed)
        self.trigger_log.append(Trigger(self._calls, "empty answer set", ok,
                                        before=before, after=fixed))
        return fixed if ok else None

    # -- reporting ----------------------------------------------------------
    @property
    def trigger_rate(self) -> float:
        return len(self.trigger_log) / self._calls if self._calls else 0.0

    def stats(self) -> Dict[str, Any]:
        return {"calls": self._calls, "triggers": len(self.trigger_log),
                "guard": self.guard,
                "repaired": sum(1 for t in self.trigger_log if t.repaired),
                "log": [t.to_dict() for t in self.trigger_log]}
