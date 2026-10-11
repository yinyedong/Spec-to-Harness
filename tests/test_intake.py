"""Intake format: the block a user types straight into the chat box.

These tests are the contract for the user-facing input. If one fails, the
documented format and the parser have drifted apart and the skill's instructions
are lying to the user.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from specharness.intake import (  # noqa: E402
    TEMPLATE,
    IntakeError,
    find_block,
    parse_block,
    parse_message,
)

BASIC = """\
#harness
name: graph_bfs_depth2
task: 给定有向边表、起点与深度 d，返回恰好 d 步可达的节点集合。
contract: 最后一行必须是 Final Answer: [n1, n2, ...]
example input:
  A -> B
  B -> C
  start: A
  d: 2
example answer: Final Answer: [C]
"""


def test_basic_block_parses():
    spec = parse_message(BASIC)
    assert spec.name == "graph_bfs_depth2"
    assert "d 步可达" in spec.description
    assert len(spec.worked_examples) == 1
    ex = spec.worked_examples[0]
    assert "A -> B" in ex.input and "d: 2" in ex.input
    assert ex.answer == "Final Answer: [C]"


def test_value_containing_a_colon_is_kept_whole():
    """`contract:` values routinely contain a colon; the split is on the first."""
    spec = parse_message(BASIC)
    assert spec.output_contract == "最后一行必须是 Final Answer: [n1, n2, ...]"
    assert spec.worked_examples[0].answer == "Final Answer: [C]"


def test_chat_around_the_block_is_ignored():
    msg = "帮我做一个 harness，谢谢！\n\n" + BASIC + "\n这样就行吗？"
    spec = parse_message(msg)
    assert spec.name == "graph_bfs_depth2"


def test_english_labels_work():
    spec = parse_message("""\
:::specharness
name: tagger
task: label each item
contract: last line is Label: <value>
example input: a b c
example answer: Label: 3
""")
    assert spec.name == "tagger"
    assert spec.worked_examples[0].answer == "Label: 3"


def test_several_examples_pair_up_in_order():
    spec = parse_message("""\
#harness
name: multi
task: t
contract: c
example input: first
example answer: A1
example input: second
example answer: A2
example input: third
example answer: A3
""")
    got = [(e.input, e.answer) for e in spec.worked_examples]
    assert got == [("first", "A1"), ("second", "A2"), ("third", "A3")]


def test_optional_fields_are_carried():
    spec = parse_message("""\
#harness
name: with_extras
task: t
contract: c
skeleton: A -> B
format: Final Answer: [<node>, ...]
fingerprint: ^\\s*\\w+\\s*->\\s*\\w+\\s*$
example input: x
example answer: y
""")
    assert spec.input_skeleton == "A -> B"
    assert spec.format_skeleton == "Final Answer: [<node>, ...]"
    assert spec.format_fingerprint == "^\\s*\\w+\\s*->\\s*\\w+\\s*$"


def test_block_ends_at_closing_marker():
    spec = parse_message("""\
#harness
name: closed
task: t
contract: c
example input: x
example answer: y
:::
this trailing prose mentions name: decoy and task: decoy
""")
    assert spec.name == "closed"


# -- error messages must be actionable -------------------------------------

def test_missing_required_fields_names_them_and_shows_template():
    with pytest.raises(IntakeError) as e:
        parse_message("#harness\nname: only_a_name\nexample input: x\nexample answer: y\n")
    msg = str(e.value)
    assert "task" in msg and "contract" in msg
    assert "#harness" in msg, "the error should show the template the user can copy"


def test_example_without_answer_is_rejected_with_reason():
    with pytest.raises(IntakeError) as e:
        parse_message("#harness\nname: n\ntask: t\ncontract: c\nexample input: x\n")
    msg = str(e.value)
    assert "example 1" in msg and "answer" in msg
    assert "selection" in msg, "the error should explain WHY an answer is required"


def test_missing_examples_entirely_is_rejected():
    with pytest.raises(IntakeError) as e:
        parse_message("#harness\nname: n\ntask: t\ncontract: c\n")
    assert "0.2667" in str(e.value)


def test_no_block_gives_the_template():
    with pytest.raises(IntakeError) as e:
        parse_message("just some ordinary chat with no block")
    assert "#harness" in str(e.value)


def test_stray_content_before_any_field_is_rejected():
    """Silently dropping the user's text is worse than refusing it."""
    with pytest.raises(IntakeError) as e:
        parse_block("this line belongs to no field\nname: n\n")
    assert "silently dropped" in str(e.value)


def test_find_block_returns_none_without_trigger():
    assert find_block("hello") is None
    assert find_block(BASIC) is not None


def test_template_parses_after_filling():
    """The shipped template must be a valid block once the placeholders are
    replaced -- otherwise the instructions we hand the user are broken."""
    filled = (TEMPLATE
              .replace("my_task", "t1")
              .replace("用一两句话说明这个任务要做什么", "do the thing")
              .replace("用一句话说明最终答案必须长什么样，例如「最后一行必须是 Final Answer: [...]」",
                       "last line is Final Answer: [...]")
              .replace("  把一条真实的输入粘在这里（可以多行）", "  some input")
              .replace("example answer: 把这条输入对应的正确答案写在这里",
                       "example answer: Final Answer: [x]"))
    spec = parse_message(filled)
    assert spec.name == "t1"
    assert spec.worked_examples


def test_brace_in_content_is_rejected_with_a_reason():
    """Braces collide with carrier slots ({input}, {s1}); catch it at intake."""
    with pytest.raises(IntakeError) as e:
        parse_message("#harness\nname: n\ntask: use {curly} here\ncontract: c\n"
                      "example input: x\nexample answer: y\n")
    assert "brace" in str(e.value)
