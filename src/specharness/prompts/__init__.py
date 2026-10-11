"""Meta-instruction templates, loaded by (skill, language).

The synthesizer's instructions are the load-bearing artifact of this method, so
they live as plain text files rather than string literals: they can be diffed,
translated, and audited without touching code.

Naming
------
``meta_<skill>_<lang>.txt``            the base meta-instruction
``meta_<skill>_principles_<lang>.txt`` the four general engineering principles
``repair_<skill>_<lang>.txt``          the "your JSON was invalid, retry" turn

``<skill>`` is the carrier's skill name (``prompt-state`` today, ``code-state``
once its base instruction is ported). ``<lang>`` is an ISO-639-1 code.

Why the principles are a separate file
--------------------------------------
Inserting this file into the base instruction is exactly what the paper's
ablation tested, and the extraction tool asserts that the research prototype
built its "with principles" arm the same way (base + insertion). Keeping them
split keeps that equivalence checkable.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

__all__ = ["load", "meta", "repair", "available", "DEFAULT_LANG"]

DEFAULT_LANG = os.environ.get("SPECHARNESS_PROMPT_LANG", "en")
DIR = Path(__file__).resolve().parent

# The anchor the base instruction ends with; the principles file is inserted
# immediately before it. Matches the research prototype's M4 assembly.
_ANCHORS = {
    "en": "The task specification follows:",
    "zh": "\u4efb\u52a1\u89c4\u683c\u5982\u4e0b\uff1a",
}


def _read(fname: str) -> str:
    p = DIR / fname
    if not p.exists():
        raise FileNotFoundError(
            "missing prompt template %s; available: %s" % (fname, ", ".join(available()))
        )
    return p.read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def load(name: str, lang: str = DEFAULT_LANG) -> str:
    """Load one template by logical name, e.g. ``load("meta", "prompt-state", "en")``."""
    return _read(name)


def meta(skill: str = "prompt-state", principles: bool = False,
         lang: str = DEFAULT_LANG) -> str:
    """The synthesizer's meta-instruction.

    ``principles=True`` inserts the four general engineering principles. This is
    the paper's ablation switch; it is the *only* difference between the two
    arms, and ``tools/dump_prompts.py`` asserts that.
    """
    # Carrier skill names use hyphens ("prompt-state"); file names use
    # underscores. Normalise here so the two spellings cannot drift apart.
    stem = (skill or "").replace("-", "_")
    base = _read("meta_%s_%s.txt" % (stem, lang)).rstrip("\n")
    if not principles:
        return base
    # The four principles are carrier-agnostic; the research prototype wrote
    # them once and reused them. Fall back rather than duplicating the file so
    # there is exactly one copy to keep honest.
    try:
        add = _read("meta_%s_principles_%s.txt" % (stem, lang))
    except FileNotFoundError:
        add = _read("meta_prompt_state_principles_%s.txt" % lang)
    anchor = _ANCHORS.get(lang)
    if anchor is None or anchor not in base:
        raise ValueError(
            "cannot insert the principles for lang=%r: anchor %r not found in the base "
            "instruction. Add the anchor to _ANCHORS when introducing a new language."
            % (lang, anchor)
        )
    return base.replace(anchor, add + "\n" + anchor)


def repair(skill: str = "prompt-state", lang: str = DEFAULT_LANG) -> str:
    """The one-turn JSON repair prompt (the prototype allowed exactly one)."""
    return _read("repair_%s_%s.txt" % (skill, lang))


def available() -> list:
    return sorted(p.name for p in DIR.glob("*.txt"))
