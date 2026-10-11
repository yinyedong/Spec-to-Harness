"""P0 acceptance gate: migrating the five research families to ``HarnessSpec``
must not change what the synthesizer is told.

This is the regression that makes the port trustworthy. ``tools/extract_specs.py``
does the migration; this test re-derives the prototype's own output and compares.

The prototype is not vendored into this repository (it is research code with its
own dependencies and hard-coded paths), so the test is skipped when
``SPECHARNESS_RESEARCH`` does not point at a checkout. That keeps CI green on a
clean clone while still running the strongest possible check wherever the
research sources are available.

Run locally with:

    set SPECHARNESS_RESEARCH=F:\\worktable\\harness研究
    pytest tests/test_spec_equivalence.py -v
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from specharness.spec import CONTRACT_HEADER, HarnessSpec  # noqa: E402

RESEARCH = os.environ.get("SPECHARNESS_RESEARCH")
FAMILIES = ["graph_bfs", "graph_parents", "agg_counting", "agg_user", "agg_timeline"]

pytestmark = pytest.mark.skipif(
    not RESEARCH or not (Path(RESEARCH) / "proto" / "m3_promptstate.py").exists(),
    reason="set SPECHARNESS_RESEARCH to a research checkout to run the equivalence gate",
)


@pytest.fixture(scope="module")
def research():
    proto = str(Path(RESEARCH).resolve() / "proto")
    sys.path.insert(0, proto)
    import m3_promptstate as m3
    from experiment_p0_preflight import TASKS
    return m3, dict(TASKS)


@pytest.mark.parametrize("family", FAMILIES)
def test_example_spec_reproduces_prototype(family, research):
    """The shipped example spec must render exactly what the prototype rendered."""
    m3, desc = research
    spec_path = REPO / "examples" / family / "spec.json"
    if not spec_path.exists():
        pytest.skip("run tools/extract_specs.py first to generate examples/")
    spec = HarnessSpec.load(spec_path)
    assert spec.render_spec_text() == m3.labeled_spec(family)


@pytest.mark.parametrize("family", FAMILIES)
def test_contract_body_round_trips(family, research):
    """The contract header is added by the renderer, not stored in the spec.

    If someone stores the header inside ``output_contract`` the rendered text
    would contain it twice; this pins the split.
    """
    m3, _ = research
    spec_path = REPO / "examples" / family / "spec.json"
    if not spec_path.exists():
        pytest.skip("run tools/extract_specs.py first")
    spec = HarnessSpec.load(spec_path)
    assert not spec.output_contract.startswith(CONTRACT_HEADER.strip())
    assert m3.IO_SCHEMA[family] == CONTRACT_HEADER + spec.output_contract


@pytest.mark.parametrize("family", FAMILIES)
def test_no_answer_leaks_into_synthesizer_input(family, research):
    """The synthesizer is told the task, never an answer.

    This is what makes the synthesis step zero-shot, and the paper states it as
    such. A leak here would silently invalidate the claim.
    """
    spec_path = REPO / "examples" / family / "spec.json"
    if not spec_path.exists():
        pytest.skip("run tools/extract_specs.py first")
    spec = HarnessSpec.load(spec_path)
    text = spec.render_spec_text()
    for ex in spec.worked_examples:
        assert ex.answer.strip() not in text, "worked-example answer leaked into the spec text"
    # The unlabeled skeleton must show placeholders, not a real answer.
    assert "<" in spec.format_skeleton and ">" in spec.format_skeleton


def test_examples_are_loadable_and_self_consistent():
    """Every shipped example must validate and round-trip through JSON."""
    ex_dir = REPO / "examples"
    found = sorted(p for p in ex_dir.glob("*/spec.json"))
    if not found:
        pytest.skip("no examples generated yet")
    for p in found:
        spec = HarnessSpec.load(p)
        rt = HarnessSpec.from_dict(json.loads(json.dumps(spec.to_dict(), ensure_ascii=False)))
        assert rt.digest() == spec.digest(), "%s changed across a JSON round-trip" % p
        assert rt.render_spec_text() == spec.render_spec_text()
