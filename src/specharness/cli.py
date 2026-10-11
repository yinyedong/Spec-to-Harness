"""Command line interface.

The one that matters for the product flow is ``synth --stdin``: it reads the
labelled block the user typed into the agent's chat box, so nothing ever has to
be written as JSON by hand.

    specharness synth --stdin --carrier code-state --out build/       # from the chat block
    specharness synth --spec spec.json --out build/                   # or from a file
    specharness render dsh --bundle build/ --id my-task --name "我的任务"
    specharness validate --bundle build/
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .backends import BackendError, CallableBackend, OpenAICompatBackend
from .bundle import HarnessBundle
from .carriers import CARRIERS, get_carrier
from .intake import IntakeError, parse_message
from .judges import get_judge
from .render import presets_root, render_dsh
from .spec import HarnessSpec, SpecError


def _say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _read_spec(args) -> HarnessSpec:
    if args.stdin:
        raw = sys.stdin.read()
        return parse_message(raw)
    if not args.spec:
        raise SystemExit("give either --spec <file> or --stdin (the chat-box block)")
    return HarnessSpec.load(args.spec)


def _backend(args):
    if args.backend == "openai":
        return OpenAICompatBackend(model=args.model, temperature=args.temperature,
                                   max_tokens=args.max_tokens)
    raise SystemExit(
        "choose a real backend with --backend openai (needs SPECHARNESS_LLM_KEY), "
        "or drive synthesis from Python with a CallableBackend for offline use"
    )


# ---------------------------------------------------------------------------
def cmd_synth(args) -> int:
    try:
        spec = _read_spec(args)
    except (IntakeError, SpecError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    _say("spec %s  digest %s" % (spec.name, spec.digest()[:12]))
    backend = _backend(args)
    from .synth import SynthesisError, synthesize
    try:
        bundle = synthesize(spec, backend, carrier=args.carrier, n=args.n,
                            judge=get_judge(args.judge), lang=args.lang,
                            progress=_say)
    except SynthesisError as exc:
        print("synthesis failed:\n%s" % exc, file=sys.stderr)
        return 3

    out = Path(args.out)
    bundle.save(out)
    _say("wrote %s" % (out / "bundle.json"))
    _say("backend usage: %s" % json.dumps(backend.usage.to_dict()))
    print(json.dumps({"bundle": str(out), "selected": bundle.selected_id,
                      "carrier": bundle.carrier,
                      "dev_score": (bundle.selected.dev_score if bundle.selected else None),
                      "candidates_ok": sum(1 for c in bundle.candidates if c.parsed_ok),
                      "n": len(bundle.candidates)}, ensure_ascii=False))
    return 0


def cmd_render(args) -> int:
    bundle = HarnessBundle.load(args.bundle)
    rep = render_dsh(bundle, preset_id=args.id, name=args.name, description=args.description,
                     out=args.presets_root, dry_run=args.dry_run)
    for f in rep["written"]:
        _say("wrote %s" % (Path(rep["target"]) / f))
    print(json.dumps(rep, ensure_ascii=False))
    if not rep["dry_run"]:
        _say("")
        _say("Adopt it: open a NEW blank session in DeepSeek Harness and pick the preset")
        _say("named %r. DSH only allows switching presets in a blank session." % args.id)
    return 0


def cmd_validate(args) -> int:
    bundle = HarnessBundle.load(args.bundle)
    problems: List[str] = []
    if not bundle.candidates:
        problems.append("bundle has no candidates")
    if bundle.selected is None and bundle.selected_value is None:
        problems.append("bundle has no selected candidate")
    if bundle.selected_value is not None:
        try:
            get_carrier(bundle.carrier)
        except ValueError as exc:
            problems.append(str(exc))
    if bundle.spec_digest and args.spec:
        spec = HarnessSpec.load(args.spec)
        if spec.digest() != bundle.spec_digest:
            problems.append(
                "bundle was synthesized from a different spec: bundle %s, spec %s. "
                "Re-select or re-synthesize rather than reusing it."
                % (bundle.spec_digest[:12], spec.digest()[:12]))
    report = {"bundle": str(args.bundle), "carrier": bundle.carrier,
              "selected": bundle.selected_id, "guard": bundle.guard,
              "candidates": len(bundle.candidates),
              "candidates_ok": sum(1 for c in bundle.candidates if c.parsed_ok),
              "problems": problems, "ok": not problems}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if problems else 0


def cmd_presets_root(args) -> int:
    print(str(presets_root(args.presets_root)))
    return 0


def cmd_doctor(args) -> int:
    """Check a rendered preset.

    This exists because DeepSeek Harness performs a health check on discovery and
    **drops an unhealthy preset silently** -- a malformed composition does not
    raise, the row just never appears. Without this command the user's only
    symptom would be "it isn't in the list", with nothing to act on.
    """
    import re as _re
    root = presets_root(args.presets_root)
    target = Path(args.preset) if os.path.isabs(args.preset) else root / args.preset
    checks: List[Dict[str, object]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("preset directory exists", target.is_dir(), str(target))
    if not target.is_dir():
        print(json.dumps({"preset": args.preset, "target": str(target),
                          "ok": False, "checks": checks}, ensure_ascii=False, indent=2))
        return 1

    for fname in ("preset.yml", "agent.cordis.yml"):
        p = target / fname
        check("%s exists and is non-empty" % fname, p.is_file() and p.stat().st_size > 0,
              "%d bytes" % (p.stat().st_size if p.is_file() else 0))

    preset_txt = (target / "preset.yml").read_text(encoding="utf-8") if (target / "preset.yml").is_file() else ""
    check("preset.yml declares a name", bool(_re.search(r"(?m)^name:\s*\S", preset_txt)))

    cordis = (target / "agent.cordis.yml").read_text(encoding="utf-8") if (target / "agent.cordis.yml").is_file() else ""
    check("agent.cordis.yml mounts a persona", "dsh-persona" in cordis)
    # The recorded real-world failure: dsh-persona requires prefix/suffix.
    check("persona uses prefix/suffix (not text)",
          "prefix:" in cordis and "suffix:" in cordis and not _re.search(r"(?m)^\s+text:", cordis),
          "the schema rejects a persona rendered with `text`")

    # Read the essence before judging the plugin requirement: a memory-system
    # preset legitimately mounts the memory plugin, and failing it for that would
    # be a false alarm on every preset this project did not write.
    essence: Dict[str, object] = {}
    hj = target / "harness.json"
    if hj.is_file():
        try:
            essence = json.loads(hj.read_text(encoding="utf-8"))
            check("harness.json is valid JSON", True)
            check("form is one DSH accepts",
                  essence.get("form") in ("memory-system", "agent-harness"),
                  "form=%r" % essence.get("form"))
            # Advisory outside this project: a preset we did not write has no
            # obligation to carry trust_notes, and failing it would be a false
            # alarm on every third-party preset in the roster.
            ours = str(essence.get("source_run") or "").startswith("specharness")
            has_notes = bool(str(essence.get("trust_notes") or "").strip())
            check("trust_notes present (limits travel with the preset)",
                  has_notes or not ours,
                  "this preset was not produced by specharness" if not ours
                  else "the measured limits should be recorded in the preset")
        except json.JSONDecodeError as exc:
            check("harness.json is valid JSON", False, str(exc)[:120])
    else:
        check("harness.json exists", False, "missing")

    needs_plugin = "meta-harness-memory" in cordis
    if essence.get("form") == "memory-system" or not essence:
        check("memory plugin declared matches the preset form", True,
              "memory-system preset: the plugin is expected"
              if needs_plugin else "not a memory preset")
    else:
        check("no memory plugin required", not needs_plugin,
              "a synthesized harness stores nothing, so it needs no npm package")

    check("no unresolved placeholders left in the persona",
          "{{cwd}}" in cordis or "{{" not in cordis)

    # The check whose absence let a silently-dropped preset ship. DSH
    # interpolates {...} as a variable reference and raises on unknown names, so
    # a single-brace token in the persona makes the preset fail its health check
    # and vanish from the preset list with no error shown anywhere. Only
    # {{name}} is legal.
    from .carriers import illegal_braces

    def _persona_body(text: str) -> str:
        out, grabbing = [], False
        for line in text.splitlines():
            if _re.match(r"\s+prefix:\s*[|>]", line):
                grabbing = True
                continue
            if grabbing:
                if _re.match(r"\s+suffix:", line):
                    break
                out.append(line)
        return "\n".join(out)

    bad = illegal_braces(_persona_body(cordis))
    check("persona braces are DSH-legal", not bad,
          ("references unregistered DSH variable(s): %s" % ", ".join(sorted(set(bad))[:6]))
          if bad else "only registered {{...}} variables present")

    ok = all(c["ok"] for c in checks)
    print(json.dumps({"preset": args.preset, "target": str(target), "ok": ok,
                      "checks": checks,
                      "hint": ("Looks mountable. Open a NEW blank session in DeepSeek "
                               "Harness and pick it by name; presets cannot be switched "
                               "inside an existing conversation.") if ok else
                              ("DSH drops unhealthy presets silently, so a failing check "
                               "here means the preset will not appear in the list.")},
                     ensure_ascii=False, indent=2))
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="specharness", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version="specharness %s" % __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("synth", help="synthesize a harness bundle")
    s.add_argument("--spec", help="path to a spec .json/.yaml file")
    s.add_argument("--stdin", action="store_true",
                   help="read the labelled #harness block from stdin (the chat-box form)")
    s.add_argument("--carrier", default="prompt-state", choices=sorted(CARRIERS))
    s.add_argument("--n", type=int, default=12, help="candidate budget (default 12)")
    s.add_argument("--judge", default="default", help="default | exact | set-f1")
    s.add_argument("--lang", default="en", help="prompt language: en | zh")
    s.add_argument("--backend", default="openai", choices=["openai"])
    s.add_argument("--model", default=os.environ.get("SPECHARNESS_MODEL", "deepseek-chat"))
    s.add_argument("--temperature", type=float, default=0.0)
    s.add_argument("--max-tokens", type=int, default=4096)
    s.add_argument("--out", required=True, help="output directory for the bundle")
    s.set_defaults(func=cmd_synth)

    r = sub.add_parser("render", help="render a bundle into something an agent can mount")
    rsub = r.add_subparsers(dest="target", required=True)
    d = rsub.add_parser("dsh", help="write a DeepSeek Harness agent preset")
    d.add_argument("--bundle", required=True)
    d.add_argument("--id", required=True, help="preset id (lowercase, dashes)")
    d.add_argument("--name", help="display name shown in the preset list")
    d.add_argument("--description", help="one-line description shown in the preset list")
    d.add_argument("--presets-root", default=None,
                   help="defaults to $DSH_HOME/.agent-presets")
    d.add_argument("--dry-run", action="store_true")
    d.set_defaults(func=cmd_render)

    v = sub.add_parser("validate", help="check a bundle is loadable and self-consistent")
    v.add_argument("--bundle", required=True)
    v.add_argument("--spec", help="also check the bundle still matches this spec")
    v.set_defaults(func=cmd_validate)

    p = sub.add_parser("presets-root", help="print where DSH looks for presets")
    p.add_argument("--presets-root", default=None)
    p.set_defaults(func=cmd_presets_root)

    doc = sub.add_parser("doctor", help="check a rendered preset before trusting it")
    doc.add_argument("--preset", required=True, help="preset id, or an absolute path")
    doc.add_argument("--presets-root", default=None)
    doc.set_defaults(func=cmd_doctor)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except BackendError as exc:
        print("backend error: %s" % exc, file=sys.stderr)
        return 4
    except FileNotFoundError as exc:
        print("file not found: %s" % exc, file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())
