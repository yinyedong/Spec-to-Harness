"""Migration tool: turn the research prototype's hard-coded task families into
portable ``HarnessSpec`` JSON files, and PROVE the move is information-
preserving.

Why this exists
---------------
``specharness.spec.HarnessSpec`` replaces three module-level dicts in the
research prototype (``DESC`` / ``IO_SCHEMA`` / ``SKELETON``) plus the function
``labeled_spec(family)``. Hand-copying those values into JSON would be an
unverifiable transcription. Instead this script reads them from the original
source, builds a spec, renders it back through the new code path, and asserts
the result is **byte-identical** to the prototype's own output.

Run it from the repository root:

    python tools/extract_specs.py --research "F:\\worktable\\harness研究"

It writes ``examples/<family>/spec.json`` and exits non-zero if any family
fails to reproduce exactly.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))

from specharness.spec import (  # noqa: E402
    CONTRACT_HEADER,
    HarnessSpec,
    WorkedExample,
)

# The five families the paper reports on. Order matters only for output.
FAMILIES = ["graph_bfs", "graph_parents", "agg_counting", "agg_user", "agg_timeline"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research", required=True,
                    help="path to the research checkout containing proto/")
    ap.add_argument("--out", default=str(REPO / "examples"))
    ap.add_argument("--check-only", action="store_true",
                    help="verify equivalence without writing example files")
    args = ap.parse_args()

    proto = Path(args.research).resolve() / "proto"
    if not (proto / "m3_promptstate.py").exists():
        print("ERROR: %s does not look like the research checkout" % proto, file=sys.stderr)
        return 2

    sys.path.insert(0, str(proto))
    # Imported for their values only. Both modules are import-safe (their CLI
    # entry points are guarded by `if __name__ == "__main__"`).
    import m3_promptstate as m3          # noqa: E402
    from experiment_p0_preflight import TASKS  # noqa: E402
    from m2_deathline import build_instance    # noqa: E402

    desc = dict(TASKS)
    failures = []
    written = []

    for fam in FAMILIES:
        if fam not in desc:
            failures.append((fam, "no description in TASKS"))
            continue
        if fam not in m3.IO_SCHEMA or fam not in m3.SKELETON:
            failures.append((fam, "missing IO_SCHEMA or SKELETON entry"))
            continue

        # 1) Recover the contract body by stripping the header the renderer adds.
        raw_contract = m3.IO_SCHEMA[fam]
        if not raw_contract.startswith(CONTRACT_HEADER):
            failures.append((fam, "IO_SCHEMA entry does not start with the expected header"))
            continue
        contract_body = raw_contract[len(CONTRACT_HEADER):]

        # 2) The unlabeled input sample. Store it in full; the renderer applies
        #    the prototype's own 1500-char truncation, so this is lossless.
        inst, _ = build_instance(fam, m3.SKELETON_SEED)
        full_prompt = inst.prompt

        # 3) A worked example is required by HarnessSpec. The prototype's
        #    selection instances come from the answered holdout; reuse the
        #    deterministic builder with the holdout seed so the example is a
        #    real instance with real truth rather than invented text.
        hold_inst, _ = build_instance(fam, getattr(m3, "HOLD_SEED_BASE", m3.SYN_SEED_BASE + 1))
        answer = hold_inst.answer
        answer_text = answer if isinstance(answer, str) else (
            "Final Answer: [%s]" % ", ".join(str(a) for a in answer)
        )

        spec = HarnessSpec(
            name=fam,
            description=desc[fam],
            output_contract=contract_body,
            worked_examples=[WorkedExample(input=hold_inst.prompt, answer=answer_text)],
            input_skeleton=full_prompt,
            format_skeleton=m3.SKELETON[fam],
        )

        # 4) The equivalence assertion: our renderer vs the prototype's function.
        ours = spec.render_spec_text()
        theirs = m3.labeled_spec(fam)
        if ours != theirs:
            first = next((i for i, (a, b) in enumerate(zip(ours, theirs)) if a != b),
                         min(len(ours), len(theirs)))
            failures.append((fam, "render differs at char %d (len %d vs %d)\n"
                                  "  ours  : %r\n  theirs: %r"
                                  % (first, len(ours), len(theirs),
                                     ours[max(0, first - 40):first + 40],
                                     theirs[max(0, first - 40):first + 40])))
            continue

        # 5) Round-trip: serializing and reading back must not change the digest.
        rt = HarnessSpec.from_dict(json.loads(json.dumps(spec.to_dict(), ensure_ascii=False)))
        if rt.digest() != spec.digest():
            failures.append((fam, "round-trip changed the spec digest"))
            continue
        if rt.render_spec_text() != theirs:
            failures.append((fam, "round-trip changed the rendered spec"))
            continue

        written.append((fam, len(ours), spec.digest()[:12]))
        if not args.check_only:
            spec.save(Path(args.out) / fam / "spec.json")

    print("=== spec extraction ===")
    for fam, n, dig in written:
        print("  OK  %-16s rendered %6d chars  digest %s" % (fam, n, dig))
    for fam, why in failures:
        print("  FAIL %-15s %s" % (fam, why))
    print()
    print("%d/%d families reproduce the prototype byte-for-byte"
          % (len(written), len(FAMILIES)))
    if not args.check_only:
        print("wrote:", args.out)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
