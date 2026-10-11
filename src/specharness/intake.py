"""Intake: turn what the user types in the chat box into a ``HarnessSpec``.

Why not a JSON file
-------------------
The first design required the user to author ``spec.json`` by hand. That is a
bad fit for the actual usage: the user is already sitting in an agent session,
and making them leave to write JSON (quotes, escapes, no comments, easy to
break with a stray brace) adds a failure mode for no benefit.

So the intake format is a small labelled block the user types directly into the
chat box. It is line-oriented, needs no quoting or escaping, accepts Chinese or
English labels, and supports multi-line values naturally.

Format
------
::

    #harness
    name: graph_bfs_depth2
    task: 给定有向边表、起点与深度 d，返回恰好 d 步可达的节点集合。
    contract: 最后一行必须是 Final Answer: [n1, n2, ...]；空集写 Final Answer: []
    example input:
      A -> B
      B -> C
      start: A
      d: 2
    example answer: Final Answer: [C]

Rules:

* The block starts at a trigger line (``#harness`` / ``:::specharness`` /
  ``:::harness``) and ends at a closing ``:::`` or the end of the message.
  Anything outside the block is ignored, so the user can chat around it.
* A field line is ``<label><colon><value>``. When the value is empty (or a bare
  ``|``), the field's value is every following line up to the next field line.
  That is how multi-line example inputs are written.
* Labels are matched case-insensitively and accept the aliases in ``LABELS``.
* ``example input`` and ``example answer`` pair up **in order of appearance**.
  At least one pair is required; more is allowed and only helps selection.
* Indentation on continuation lines is preserved except for the common leading
  indent, so pasted blocks keep their shape without the user fighting it.

This module is deliberately free of any dependency on the synthesis pipeline:
it only produces a validated ``HarnessSpec`` or raises ``IntakeError`` with a
message we can show the user verbatim.
"""

from __future__ import annotations

import re
import textwrap
from typing import Dict, List, Optional, Sequence, Tuple

from .spec import HarnessSpec, SpecError, WorkedExample

__all__ = [
    "IntakeError",
    "parse_block",
    "find_block",
    "parse_message",
    "TEMPLATE",
    "TRIGGERS",
]

TRIGGERS = ("#harness", ":::specharness", ":::harness")
END_MARKERS = (":::", "::end", "#end")

# label alias -> canonical field name
LABELS: Dict[str, str] = {
    # name
    "name": "name", "名称": "name", "名字": "name",
    # task description
    "task": "task", "任务": "task", "说明": "task", "任务说明": "task",
    "description": "task",
    # output contract
    "contract": "contract", "交付": "contract", "交付契约": "contract",
    "输出契约": "contract", "output contract": "contract", "deliverable": "contract",
    # example input
    "example input": "example_input", "example-input": "example_input",
    "input": "example_input", "示例输入": "example_input", "输入": "example_input",
    # example answer
    "example answer": "example_answer", "example-answer": "example_answer",
    "answer": "example_answer", "示例答案": "example_answer", "答案": "example_answer",
    # optional: unlabeled input sample
    "skeleton": "skeleton", "input skeleton": "skeleton",
    "输入骨架": "skeleton", "骨架": "skeleton",
    # optional: format skeleton (placeholders, not an answer)
    "format": "format_skeleton", "format skeleton": "format_skeleton",
    "格式骨架": "format_skeleton", "格式": "format_skeleton",
    # optional: runtime format fingerprint (a regex)
    "fingerprint": "fingerprint", "指纹": "fingerprint",
    "format fingerprint": "fingerprint",
}

# A field line: label is a known alias followed by a colon. Anchored at line
# start so that a label word appearing *inside* pasted content is not a field.
_FIELD_RE = re.compile(r"^(?P<label>[^\n:：]{1,24})\s*[:：]\s*(?P<rest>.*)$")

_ORDER = ("name", "task", "contract", "example_input", "example_answer",
          "skeleton", "format_skeleton", "fingerprint")


class IntakeError(ValueError):
    """A problem the user can fix, phrased for them."""


def find_block(message: str) -> Optional[str]:
    """Return the harness block inside ``message``, or None if there is none."""
    lines = (message or "").splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.strip().lower() in TRIGGERS:
            start = i + 1
            break
    if start is None:
        return None
    out: List[str] = []
    for ln in lines[start:]:
        if ln.strip().lower() in END_MARKERS:
            break
        out.append(ln)
    return "\n".join(out)


def _split_fields(body: str) -> List[Tuple[str, str]]:
    """Split a block body into ``(canonical_field, raw_value)`` pairs."""
    lines = body.splitlines()
    fields: List[Tuple[str, List[str]]] = []
    for ln in lines:
        m = _FIELD_RE.match(ln)
        canon = None
        if m:
            canon = LABELS.get(m.group("label").strip().lower())
        if canon:
            rest = m.group("rest").strip()
            if rest in ("", "|", ">"):
                rest = ""
            fields.append((canon, [rest] if rest else []))
        elif fields:
            fields[-1][1].append(ln)
        elif ln.strip():
            raise IntakeError(
                "this line is outside any field, so it would be silently dropped:\n"
                "    %s\n"
                "Every line must follow a field label such as `task:` or `contract:`, "
                "or be a continuation line under one." % ln.strip()[:120]
            )
    return [(c, _dedent(v)) for c, v in fields]


def _dedent(lines: Sequence[str]) -> str:
    """Drop the common leading indent, then strip outer blank lines."""
    block = "\n".join(lines)
    if not block.strip():
        return ""
    return textwrap.dedent(block).strip("\n").strip()


def parse_block(body: str) -> HarnessSpec:
    """Parse a harness block body (the part after the trigger line)."""
    fields = _split_fields(body)
    seen: Dict[str, str] = {}
    examples: List[Tuple[Optional[str], Optional[str]]] = []
    for canon, value in fields:
        if canon in ("example_input", "example_answer"):
            if canon == "example_input":
                examples.append((value or None, None))
            else:
                if examples and examples[-1][1] is None:
                    examples[-1] = (examples[-1][0], value or None)
                else:
                    examples.append((None, value or None))
            continue
        if canon in seen:
            raise IntakeError(
                "field `%s` is given more than once; keep one value per block" % canon
            )
        seen[canon] = value

    missing = [f for f in ("name", "task", "contract") if not seen.get(f)]
    if missing:
        pretty = {"name": "name", "task": "task", "contract": "contract"}
        raise IntakeError(
            "the harness block is missing required field(s): %s\n"
            "Use this template:\n\n%s"
            % (", ".join(pretty[m] for m in missing), textwrap.indent(TEMPLATE, "    "))
        )

    if not examples:
        raise IntakeError(
            "no answered example was given. At least one `example input:` plus "
            "`example answer:` pair is required: selection accounts for 0.2667 of the "
            "reported score, and without an answered example there is nothing to select "
            "on.\n\nUse this template:\n\n%s" % textwrap.indent(TEMPLATE, "    ")
        )
    for i, (inp, ans) in enumerate(examples, 1):
        if inp is None:
            raise IntakeError("example %d has an `example answer:` but no `example input:`" % i)
        if ans is None:
            raise IntakeError(
                "example %d has an `example input:` but no `example answer:`. "
                "Every example input needs its answer -- that is what selection runs on." % i
            )

    try:
        return HarnessSpec(
            name=seen["name"],
            description=seen["task"],
            output_contract=seen["contract"],
            worked_examples=[WorkedExample(input=i, answer=a) for i, a in examples],
            input_skeleton=seen.get("skeleton", ""),
            format_skeleton=seen.get("format_skeleton", ""),
            format_fingerprint=seen.get("fingerprint") or None,
        )
    except SpecError as exc:
        raise IntakeError(str(exc)) from exc


def parse_message(message: str) -> HarnessSpec:
    """Find and parse the harness block in a chat message."""
    body = find_block(message)
    if body is None:
        raise IntakeError(
            "no harness block found. Start one with a line containing only `#harness`.\n\n"
            "Use this template:\n\n%s" % textwrap.indent(TEMPLATE, "    ")
        )
    return parse_block(body)


TEMPLATE = """\
#harness
name: my_task
task: 用一两句话说明这个任务要做什么
contract: 用一句话说明最终答案必须长什么样，例如「最后一行必须是 Final Answer: [...]」
example input:
  把一条真实的输入粘在这里（可以多行）
example answer: 把这条输入对应的正确答案写在这里
"""
