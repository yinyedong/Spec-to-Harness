"""Dump the synthesizer's meta-instructions out of the research prototype into
``src/specharness/prompts/``.

Same rationale as ``extract_specs.py``: the instructions are the load-bearing
artifact of the whole method, so they are extracted programmatically rather
than retyped. This script writes the **Chinese** originals verbatim; the English
translations live beside them in the same directory and are maintained by hand.

    python tools/dump_prompts.py --research "F:\\worktable\\harness研究"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = REPO / "src" / "specharness" / "prompts"

# (source attribute name in m3_promptstate, output file name)
WANTED = [
    ("M3_META", "meta_prompt_state_zh.txt"),
    ("M4_ADDENDUM", "meta_prompt_state_principles_zh.txt"),
    ("M3_REPAIR", "repair_prompt_state_zh.txt"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research", required=True)
    args = ap.parse_args()

    proto = Path(args.research).resolve() / "proto"
    sys.path.insert(0, str(proto))
    import m3_promptstate as m3  # noqa: E402

    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for attr, fname in WANTED:
        val = getattr(m3, attr, None)
        if not isinstance(val, str) or not val.strip():
            missing.append(attr)
            continue
        (OUT / fname).write_text(val, encoding="utf-8")
        print("  wrote %-40s %5d chars" % (fname, len(val)))

    # Sanity: the assembled M4 meta must equal M3 + addendum in the same order
    # the prototype builds it, so the reviewer can see the four principles are
    # the ONLY difference between the two arms.
    m3m = getattr(m3, "M3_META", "")
    m4m = getattr(m3, "M4_META", "")
    add = getattr(m3, "M4_ADDENDUM", "")
    anchor = "\u4efb\u52a1\u89c4\u683c\u5982\u4e0b\uff1a"  # 任务规格如下：
    rebuilt = m3m.replace(anchor, add + "\n" + anchor)
    print()
    print("M4_META == M3_META with addendum inserted:", rebuilt == m4m)
    if rebuilt != m4m:
        print("  !! the prototype builds M4_META differently than assumed")
        return 1

    if missing:
        print("MISSING attributes:", missing)
        return 1
    print("prompts written to", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
