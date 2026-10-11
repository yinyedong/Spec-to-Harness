"""Default judges for selection.

Selection needs to know what "correct" means, and the library cannot infer that
from a task description. Rather than pretend otherwise, this module provides one
explicit default and the interface to replace it.

The default is deliberately conservative:

* Pull the answer payload out of the delivery form (the part after the last
  ``:`` on the answer line, or a bracketed list).
* If **both** sides parse as a list, use set-F1 -- the paper's graph metric.
* Otherwise use normalised exact match -- the paper's aggregation metric.

That covers both metric families the paper reports, and it is documented as a
convenience. Anything subtler (rubrics, partial credit, unit tolerance) should
pass its own ``judge`` to ``synthesize``.
"""

from __future__ import annotations

import re
from typing import Callable, List, Optional

__all__ = ["default_judge", "exact_match", "set_f1", "extract_payload"]

_BRACKET_RE = re.compile(r"[\[\{]([^\]\}]*)[\]\}]")
_WS_RE = re.compile(r"\s+")


def extract_payload(text: str) -> str:
    """Best-effort extraction of the answer from a formatted response.

    Mirrors the rescue rule the paper scored every arm with: prefer the payload
    after a known delivery prefix, else take the last bracketed list.
    """
    t = (text or "").strip()
    if not t:
        return ""
    low = t.lower()
    for prefix in ("final answer", "label", "user", "date"):
        i = low.rfind(prefix)
        if i != -1:
            rest = t[i + len(prefix):].lstrip(" :\uff1a")
            if rest:
                first = rest.splitlines()[0].strip().rstrip(".,;")
                if first:
                    return first
    hits = _BRACKET_RE.findall(t)
    if hits:
        return hits[-1]
    return t.splitlines()[-1].strip() if t.splitlines() else t


def _norm(s: str) -> str:
    return _WS_RE.sub(" ", (s or "").strip().lower()).strip(" .,;:")


def _as_list(s: str) -> Optional[List[str]]:
    body = s
    m = _BRACKET_RE.search(s)
    if m:
        body = m.group(1)
    elif "," not in s:
        return None
    parts = [_norm(p.strip().strip("'\"")) for p in body.split(",")]
    parts = [p for p in parts if p]
    return parts or None


def exact_match(prediction: str, expected: str) -> float:
    return 1.0 if _norm(extract_payload(prediction)) == _norm(extract_payload(expected)) else 0.0


def set_f1(prediction: str, expected: str) -> float:
    p = set(_as_list(extract_payload(prediction)) or [])
    e = set(_as_list(extract_payload(expected)) or [])
    if not p and not e:
        return 1.0
    if not p or not e:
        return 0.0
    tp = len(p & e)
    if not tp:
        return 0.0
    prec, rec = tp / len(p), tp / len(e)
    return 2 * prec * rec / (prec + rec)


def default_judge(prediction: str, expected: str) -> float:
    """Set-F1 when both sides are lists, exact match otherwise."""
    if _as_list(extract_payload(expected)) is not None:
        return set_f1(prediction, expected)
    return exact_match(prediction, expected)


JUDGES = {"default": default_judge, "exact": exact_match, "set-f1": set_f1}


def get_judge(name: str) -> Callable[[str, str], float]:
    if name not in JUDGES:
        raise ValueError("unknown judge %r; available: %s" % (name, ", ".join(sorted(JUDGES))))
    return JUDGES[name]
