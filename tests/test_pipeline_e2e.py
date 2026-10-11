"""End-to-end, offline: chat-box block -> 12 candidates -> selection -> bundle
-> runtime with guard -> DSH preset.

Uses ``CallableBackend`` so the whole product flow is exercised without a
network call. This is the acceptance test for phases P1-P3: if it passes, the
synthesis, carrier, guard and renderer are wired together correctly.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from specharness.backends import CallableBackend  # noqa: E402
from specharness.bundle import HarnessBundle  # noqa: E402
from specharness.carriers import (BraceError, CodeStateCarrier,  # noqa: E402
                                  PromptStateCarrier, get_carrier, guard_braces,
                                  illegal_braces)
from specharness.runtime import Runtime, answer_is_empty  # noqa: E402
from specharness.intake import parse_message  # noqa: E402
from specharness.judges import default_judge  # noqa: E402
from specharness.render import essence_for, render_dsh  # noqa: E402
from specharness.sandbox import Sandbox  # noqa: E402
from specharness.synth import synthesize  # noqa: E402

BLOCK = """\
#harness
name: demo_task
task: 给定边表与起点，返回一步可达的节点。
contract: 最后一行必须是 Final Answer: [n1, n2, ...]
example input: A -> B
example answer: Final Answer: [B]
"""


# -- fake synthesizer ------------------------------------------------------
def _good_prompt_state(_prompt: str) -> str:
    return json.dumps({
        "output_contract": "last line is Final Answer: [n1, ...]",
        "stages": [{"name": "answer", "template": "Extract reachable nodes.\n{input}"}],
    }, ensure_ascii=False)


class FakeSynthesizer:
    """Returns a valid prompt-state harness, then answers like a working harness.

    The same backend is used for synthesis and for running the harness, which is
    what the real CLI does too.
    """

    def __init__(self, reply: str = "Final Answer: [B]") -> None:
        self.reply = reply
        self.seen: list = []

    def __call__(self, prompt: str) -> str:
        self.seen.append(prompt)
        if "designing" in prompt or "output_contract" in prompt and "stages" in prompt:
            return _good_prompt_state(prompt)
        return self.reply


def test_full_flow_offline(tmp_path):
    spec = parse_message(BLOCK)
    backend = CallableBackend(FakeSynthesizer())

    bundle = synthesize(spec, backend, carrier="prompt-state", n=12,
                        judge=default_judge, progress=lambda _m: None)

    assert len(bundle.candidates) == 12
    assert all(c.parsed_ok for c in bundle.candidates), "every fake candidate should parse"
    assert bundle.selected_id is not None
    assert bundle.selected.dev_score == 1.0
    assert bundle.spec_digest == spec.digest()

    # -- persists and reloads identically
    bundle.save(tmp_path / "b")
    back = HarnessBundle.load(tmp_path / "b")
    assert back.selected_id == bundle.selected_id
    assert back.carrier == bundle.carrier
    assert back.spec_digest == bundle.spec_digest
    assert len(back.candidates) == 12
    assert back.selected_value == bundle.selected_value

    # -- candidate sources are written out for a human to read
    assert (tmp_path / "b" / "candidates" / "c01.txt").exists()

    # -- runtime answers
    rt = Runtime(back, CallableBackend(lambda _p: "Final Answer: [B]"))
    assert rt.solve("A -> B") == "Final Answer: [B]"
    assert rt.trigger_log == [], "a non-empty answer must not trigger the guard"


def test_guard_is_label_free_and_fires_only_on_empty(tmp_path):
    """The guard must not have access to, or use, the expected answer."""
    import inspect
    from specharness import runtime as rt_mod

    sig = inspect.signature(Runtime.__init__)
    assert not any("truth" in p or "answer" in p or "expect" in p
                   for p in sig.parameters), \
        "Runtime must not accept ground truth: the trigger has to be label-free"
    assert not any("truth" in p or "answer" in p or "expect" in p
                   for p in inspect.signature(Runtime.solve).parameters)

    # The trigger itself sees only the artifact's output.
    assert answer_is_empty("Final Answer: []")
    assert answer_is_empty("")
    assert answer_is_empty("Label: none")
    assert not answer_is_empty("Final Answer: [B]")


def test_guard_repairs_an_empty_answer(tmp_path):
    spec = parse_message(BLOCK)
    bundle = synthesize(spec, CallableBackend(FakeSynthesizer()), n=2,
                        judge=default_judge, progress=lambda _m: None)

    calls = {"n": 0}

    def backend(prompt: str) -> str:
        calls["n"] += 1
        # The harness itself answers empty; the repair turn answers correctly.
        if "redo ONLY the extraction" in prompt:
            return "Final Answer: [B]"
        return "Final Answer: []"

    rt = Runtime(bundle, CallableBackend(backend))
    out = rt.solve("A -> B")
    assert out == "Final Answer: [B]", "the guard should have repaired the empty answer"
    assert len(rt.trigger_log) == 1 and rt.trigger_log[0].repaired
    assert rt.stats()["triggers"] == 1

    # Guard off => the silent failure is returned as-is, and that is recorded.
    rt2 = Runtime(bundle, CallableBackend(lambda p: "Final Answer: []"), guard="off")
    assert rt2.solve("A -> B") == "Final Answer: []"
    assert Bundle_guard_flag(bundle) == "on", "bundle default guard state is 'on'"


def Bundle_guard_flag(b):
    return b.guard


def test_render_writes_a_discoverable_preset(tmp_path, monkeypatch):
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "dshhome"))
    spec = parse_message(BLOCK)
    bundle = synthesize(spec, CallableBackend(FakeSynthesizer()), n=2,
                        judge=default_judge, progress=lambda _m: None)

    rep = render_dsh(bundle, preset_id="demo-task", name="演示任务",
                     description="synthesized demo")
    target = Path(rep["target"])
    assert target == tmp_path / "dshhome" / ".agent-presets" / "demo-task"
    for f in ("preset.yml", "agent.cordis.yml", "harness.json"):
        assert (target / f).exists(), "%s missing" % f

    cordis = (target / "agent.cordis.yml").read_text(encoding="utf-8")
    # The recorded real-world failure: dsh-persona needs prefix/suffix, not text.
    assert "prefix:" in cordis and "suffix:" in cordis
    assert "\n    text:" not in cordis
    # A synthesized harness installs no extra npm package.
    assert "meta-harness-memory" not in cordis
    assert rep["mounts_need_plugin"] is False

    essence = json.loads((target / "harness.json").read_text(encoding="utf-8"))
    assert essence["form"] == "agent-harness"
    assert essence["memory"]["selection"] == "none"
    assert "silent" in essence["trust_notes"], "the limits must travel with the preset"

    preset = (target / "preset.yml").read_text(encoding="utf-8")
    assert "name:" in preset and "order:" in preset


def test_render_rejects_a_bad_preset_id(tmp_path):
    spec = parse_message(BLOCK)
    bundle = synthesize(spec, CallableBackend(FakeSynthesizer()), n=1,
                        judge=default_judge, progress=lambda _m: None)
    with pytest.raises(ValueError):
        render_dsh(bundle, preset_id="Not Allowed!", out=str(tmp_path))


# -- code-state carrier ----------------------------------------------------
def test_code_state_sandbox_blocks_imports_and_runs_clean_code():
    box = Sandbox(llm=lambda _p: "x", timeout=5.0)

    bad = "import os\ndef solve(task_input: str) -> str:\n    return os.getcwd()\n"
    r = box.run(bad, "x")
    assert not r.ok and "not allowed" in r.error

    good = ("def solve(task_input: str) -> str:\n"
            "    return 'Final Answer: [' + task_input.strip() + ']'\n")
    r = box.run(good, "B")
    assert r.ok and r.output == "Final Answer: [B]"
    assert r.llm_calls == 0, "a parser-style harness should need no model calls"


def test_code_state_sandbox_times_out():
    box = Sandbox(llm=lambda _p: "x", timeout=0.5)
    spin = "def solve(task_input: str) -> str:\n    while True:\n        pass\n"
    r = box.run(spin, "x")
    assert not r.ok and "timeout" in r.error


def test_code_state_carrier_parses_and_fingerprints():
    car = get_carrier("code-state")
    src = "def solve(task_input: str) -> str:\n    return 'x'\n"
    assert car.parse(src).ok
    assert not car.parse("def other(): pass").ok
    # formatting-only differences are the same idea
    a = car.fingerprint(src)
    b = car.fingerprint("def solve(task_input: str) -> str:\n    # comment\n    return 'x'\n")
    assert a == b


def test_prompt_state_carrier_rejects_bad_programs():
    car = PromptStateCarrier()
    assert not car.parse("not json").ok
    assert not car.parse('{"stages": []}').ok
    assert not car.parse('{"output_contract": "c", "stages": [{"template": "t {s9}"}]}').ok
    five = {"output_contract": "c",
            "stages": [{"template": "t%d" % i} for i in range(5)]}
    assert not car.parse(json.dumps(five)).ok


# -- the brace defect ------------------------------------------------------
def test_persona_never_carries_an_input_slot():
    """Regression for a preset that DSH dropped silently.

    DSH interpolates ``{...}`` in a persona as a variable reference and raises on
    any name it does not know. A harness whose stage templates contain ``{input}``
    or ``{sN}`` therefore produced a preset that failed its health check and
    vanished from the preset list with no error anywhere. DSH's legal spelling is
    ``{{input}}``; ``{sN}`` has no DSH equivalent and becomes prose.
    """
    car = PromptStateCarrier()
    prog = {
        "output_contract": "last line is Final Answer: [...]",
        "stages": [
            {"name": "extract", "template": "Extract from:\n{input}"},
            {"name": "answer", "template": "Given {s1}, answer for {input}"},
        ],
    }
    art = car.as_artifact(prog)

    assert "{{input}}" not in art, "{{input}} is not a registered DSH variable"
    assert illegal_braces(art) == [], "as_artifact emitted a DSH-rejected variable"
    assert "{input}" not in art, "the slot should be prose, not a brace token"
    assert "the user's request" in art
    assert "{s1}" not in art, "a stage reference cannot be a DSH variable"
    assert "step 1" in art


def test_guard_braces_rejects_unregistered_dsh_variables():
    """Emitting a preset that aborts the turn is worse than failing loudly."""
    with pytest.raises(BraceError) as e:
        guard_braces("... {{input}} ...", where="persona")
    assert "registered" in str(e.value)

    # The registered three pass; single braces are inert rather than errors.
    guard_braces("prefix {{model}} / {{provider}} / {{cwd}} and {input} is inert")


def test_illegal_braces_flags_double_braces_only():
    # Only {{...}} is interpolated, so only {{...}} can be wrong.
    assert illegal_braces("a {{cwd}} b {{model}} c {{provider}} d") == []
    assert illegal_braces("a {{input}} b") == ["{{input}}"]
    assert illegal_braces("a {input} b") == [], "single braces are inert"
    assert illegal_braces("a {{examples_section}} b") == ["{{examples_section}}"]


def test_doctor_catches_the_brace_defect(tmp_path, monkeypatch):
    """doctor must catch it; that is the whole point of the command."""
    from specharness import cli

    monkeypatch.setenv("DSH_HOME", str(tmp_path / "dsh"))
    spec = parse_message(BLOCK)
    bundle = synthesize(spec, CallableBackend(FakeSynthesizer()), n=1,
                        judge=default_judge, progress=lambda _m: None)
    rep = render_dsh(bundle, preset_id="brace-check", name="b")
    assert cli.main(["doctor", "--preset", rep["target"]]) == 0

    # Break it the way the real failure did -- an unregistered {{variable}}
    # **inside the persona prefix**, which is where DSH interpolates -- and
    # require a non-zero exit.
    cordis = Path(rep["target"]) / "agent.cordis.yml"
    text = cordis.read_text(encoding="utf-8")
    cordis.write_text(
        text.replace("    prefix: |\n", "    prefix: |\n      {{input}}\n", 1),
        encoding="utf-8")
    assert cli.main(["doctor", "--preset", rep["target"]]) == 1
