"""Render a bundle into a DeepSeek Harness agent preset.

The output is the format ``@deepseek-ai/dsh-agent-presets`` discovers: a
directory under ``$DSH_HOME/.agent-presets/<id>/`` containing ``preset.yml``
(metadata it scans for), ``agent.cordis.yml`` (the plugin assembly that IS the
harness) and ``harness.json`` (the essence, kept for provenance).

Deliberate choices
------------------
* **No memory plugin.** ``dsh-meta-harness``'s renderer injects
  ``@deepseek-ai/dsh-meta-harness-memory`` only when ``form == "memory-system"``.
  A synthesized harness uses no memory, so it uses ``form: "agent-harness"`` and
  the user installs **no extra npm package**. That is why this renderer can
  produce a working preset without shelling out to that project.
* **``prefix`` / ``suffix``, never ``text``.** The DSH ``dsh-persona`` schema
  changed to require ``prefix``; a preset rendered with ``text`` mounts with a
  missing-field rejection. This is a recorded real-world failure, not a guess.
* **The harness goes in the persona prefix and nowhere else**, so a human
  reviewing the preset can see exactly what will be prepended to their model.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .bundle import HarnessBundle
from .carriers import get_carrier

__all__ = ["render_dsh", "presets_root", "essence_for", "desktop_patch_path",
           "register_desktop"]

# Files DSH writes into the profile; the preset only needs to be discovered.
DEFAULT_ORDER = 99

# The desktop build does NOT scan presets_root(). Its roster is declared in the
# profile's cordis.patch.yml, one insert block per preset. Writing a directory
# succeeds and changes nothing the user can see, which is exactly how the first
# version of this renderer failed.
DESKTOP_PROFILE = "desktop"
DONOR_PRESET = "tsf-terse"   # an existing declaration whose plugin assembly we clone


def dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def desktop_patch_path(profile: str = DESKTOP_PROFILE) -> Path:
    return dsh_home() / "profiles" / profile / "cordis.patch.yml"


def presets_root(explicit: Optional[str] = None) -> Path:
    """Where the *hosted/web* variant looks for user presets.

    The desktop build ignores this path entirely -- see ``desktop_patch_path``.
    """
    if explicit:
        return Path(explicit)
    return dsh_home() / ".agent-presets"


def _yaml_block(text: str, indent: str = "      ") -> str:
    """Render ``text`` as a YAML literal block scalar body."""
    return "\n".join(indent + ln if ln.strip() else "" for ln in text.splitlines())


def _persona_of(cordis_text: str) -> str:
    """Pull the harness text back out of a rendered agent.cordis.yml."""
    m = re.search(r"(?m)^    prefix: [|>]-?\n(.*?)\n    suffix:", cordis_text, re.S)
    if not m:
        raise ValueError("no persona prefix found in the rendered composition")
    body = m.group(1)
    return "\n".join(l[6:] if l.startswith("      ") else l
                     for l in body.splitlines()).strip()


def register_desktop(preset_id: str, name: str, persona: str,
                     description: str = "Synthesized harness",
                     order: int = 60, donor: str = DONOR_PRESET,
                     patch: Optional[Path] = None) -> Dict[str, Any]:
    """Declare the preset in the desktop profile's ``cordis.patch.yml``.

    The plugin assembly is cloned from an existing declaration rather than
    authored here: that assembly is already known to mount, and guessing at the
    tool surface would re-introduce exactly the class of failure this fixes.

    The file is backed up and the edit is a single appended block, so it can be
    undone by deleting that block or restoring the backup.
    """
    patch = Path(patch) if patch else desktop_patch_path()
    if not patch.is_file():
        raise FileNotFoundError("no desktop profile config at %s" % patch)

    text = patch.read_text(encoding="utf-8")
    if ("id: %s" % preset_id) in text:
        return {"registered": False, "already_present": True, "patch": str(patch)}

    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if l.rstrip() == "- insert:"]
    block = None
    for si, s in enumerate(starts):
        end = starts[si + 1] if si + 1 < len(starts) else len(lines)
        chunk = lines[s:end]
        if any(("id: %s" % donor) == l.strip() for l in chunk):
            block = chunk
            break
    if block is None:
        raise ValueError(
            "donor preset %r not found in %s; cannot clone a known-good plugin "
            "assembly" % (donor, patch))

    out = []
    for l in block:
        # The loader row id carries a leading dash, which a naive
        # `startswith("id: preset-")` test misses -- and leaving it unchanged
        # collides with the donor's own row.
        out.append("    - id: preset-%s" % preset_id if "id: preset-" in l else l)
    body = "\n".join(out)

    body = body.replace("        id: %s" % donor, "        id: %s" % preset_id, 1)
    body = re.sub(r'(?m)^        name: ".*"$',
                  '        name: %s' % json.dumps(name, ensure_ascii=False), body, count=1)
    body = re.sub(r'(?m)^        description: ".*"$',
                  '        description: %s' % json.dumps(description, ensure_ascii=False),
                  body, count=1)
    body = re.sub(r'(?m)^        order: \d+$', '        order: %d' % order, body, count=1)

    m = re.search(r"(?m)^(\s+)prefix: [|>]-?\n", body)
    if not m:
        raise ValueError("donor block has no persona prefix to replace")
    indent = m.group(1)
    after = body[m.end():]
    stop = re.search(r"(?m)^%s(?!\s)" % re.escape(indent), after)
    body = (body[:m.end()] + _yaml_block(persona, indent + "  ") + "\n"
            + (after[stop.start():] if stop else ""))

    backup = patch.with_name("%s.bak-%s" % (patch.name, time.strftime("%Y%m%d-%H%M%S")))
    shutil.copyfile(patch, backup)
    patch.write_text(text.rstrip("\n") + "\n\n" + body.rstrip("\n") + "\n",
                     encoding="utf-8")
    return {"registered": True, "patch": str(patch), "backup": str(backup),
            "preset_id": preset_id, "donor": donor}


def essence_for(bundle: HarnessBundle, preset_id: str, name: str,
                description: str) -> Dict[str, Any]:
    """Build the essence object.

    ``trust_notes`` is where the product states its own limits at the point of
    use, because the paper's measurements say the user cannot discover them by
    watching the harness run.
    """
    carrier = get_carrier(bundle.carrier)
    sel = bundle.selected
    prompt_template = carrier.as_artifact(bundle.selected_value) if sel else ""
    notes = [
        "Synthesized zero-shot from a task description, an output contract and "
        "%d answered example(s); no labeled task set was used." % bundle.selection_examples_used,
        "This is best-of-%d sampling from one prompt at temperature=0, not a search."
        % len(bundle.candidates),
        "Runtime guard: %s. It fires only when the harness returns an empty answer set "
        "and never reads the expected answer." % bundle.guard,
        "Known limit: failure is mostly silent. In the paper's measurement only 6.0%% of "
        "failures raised a detectable error. A change in input surface form can drop "
        "accuracy sharply without any error being raised.",
    ]
    if bundle.notes:
        notes += list(bundle.notes)
    return {
        "form": carrier.form,
        "source_run": "specharness %s / %s" % (bundle.created_at, bundle.spec_digest[:12]),
        "winner": bundle.selected_id or "none",
        "prompt_template": prompt_template,
        # A synthesized harness carries no memory: selection is by answered
        # example at synthesis time, not by retrieval at run time.
        "memory": {"selection": "none",
                   "detail": "Synthesized harness: no store/retrieve strategy."},
        "learning": {"trigger": "accumulate", "detail": "unused (selection=none)"},
        "axes": ["synthesized", bundle.carrier],
        "components": ["persona-rule", "output-contract",
                       "label-free-guard" if bundle.guard == "on" else "guard-off"],
        "hypothesis": "A harness synthesized from the delivery contract and one answered "
                      "example can beat a hand-written task-agnostic prompt on this task.",
        "val_scores": {"answered examples (selection)":
                       (bundle.selected.dev_score if bundle.selected else None)},
        "test_scores": {},
        "seed_examples": [],
        "trust_notes": " ".join(notes),
    }


def render_dsh(bundle: HarnessBundle, preset_id: str, name: Optional[str] = None,
               description: Optional[str] = None, out: Optional[str] = None,
               order: int = DEFAULT_ORDER, dry_run: bool = False) -> Dict[str, Any]:
    """Write one preset directory. Returns a report of what was written."""
    if not re.match(r"^[a-z0-9][a-z0-9._-]{0,63}$", preset_id or ""):
        raise ValueError("preset_id must be lowercase letters, digits, dot, dash or "
                         "underscore, starting with a letter or digit (got %r)" % preset_id)
    carrier = get_carrier(bundle.carrier)
    if bundle.selected_value is None:
        raise ValueError("bundle has no selected harness to render")

    target = presets_root(out) / preset_id
    essence = essence_for(bundle, preset_id, name or preset_id,
                          description or "Synthesized harness")
    persona = carrier.as_artifact(bundle.selected_value)

    preset_yml = "name: %s\ndescription: %s\norder: %d\n" % (
        json.dumps(name or preset_id, ensure_ascii=False),
        json.dumps(description or "Synthesized harness", ensure_ascii=False),
        order)

    cordis = _cordis_yaml(persona)
    harness_json = json.dumps(essence, ensure_ascii=False, indent=2) + "\n"

    written: List[str] = []
    if not dry_run:
        target.mkdir(parents=True, exist_ok=True)
        (target / "preset.yml").write_text(preset_yml, encoding="utf-8")
        (target / "agent.cordis.yml").write_text(cordis, encoding="utf-8")
        (target / "harness.json").write_text(harness_json, encoding="utf-8")
        written = ["preset.yml", "agent.cordis.yml", "harness.json"]

    # A desktop profile declares its roster in cordis.patch.yml and does not read
    # the directory at all. Registering there as well is what makes the preset
    # actually appear; skipping it is how the first version of this renderer
    # produced a preset that existed, validated, and was invisible.
    desktop: Dict[str, Any] = {}
    if not dry_run:
        patch = desktop_patch_path()
        if patch.is_file():
            try:
                desktop = register_desktop(preset_id, name or preset_id, persona,
                                           description or "Synthesized harness",
                                           order=order, patch=patch)
            except Exception as exc:  # report it, never silently skip
                desktop = {"registered": False, "error": str(exc), "patch": str(patch)}

    report: Dict[str, Any] = {"preset_id": preset_id, "target": str(target),
                              "written": written, "dry_run": dry_run,
                              "carrier": bundle.carrier,
                              "persona_chars": len(persona),
                              "mounts_need_plugin": False}
    if dry_run:
        report["note"] = "dry run: nothing written"
    elif desktop.get("registered"):
        report["host"] = "desktop"
        report["desktop"] = desktop
        report["note"] = ("Registered with the desktop build in cordis.patch.yml. "
                          "Restart DeepSeek Harness, then pick the preset in a new "
                          "blank session. Undo by restoring the backup.")
    elif desktop.get("already_present"):
        report["host"] = "desktop"
        report["desktop"] = desktop
        report["note"] = "Already declared in the desktop profile; left unchanged."
    elif desktop:
        report["host"] = "desktop"
        report["desktop"] = desktop
        report["note"] = ("Directory written, but the desktop registration FAILED: %s"
                          % desktop.get("error"))
    else:
        report["host"] = "directory"
        report["note"] = ("No desktop profile found, so the preset was written to the "
                          "user preset directory. If your DSH does not list it, your "
                          "build may declare presets somewhere else.")
    return report


def _cordis_yaml(persona: str) -> str:
    """The plugin assembly. Mirrors ``dsh-meta-harness``'s renderer minus memory."""
    lines = [
        "# Generated by specharness. Do not hand-edit: regenerate from the bundle,",
        "# or the preset stops matching the harness that was measured.",
        "",
        "- id: persona",
        "  name: '@deepseek-ai/dsh-persona'",
        "  config:",
        "    prefix: |",
        _yaml_block(persona),
        "    suffix: Your working directory is {{cwd}}.",
        "",
        "- id: agent-instructions",
        "  name: '@deepseek-ai/dsh-agent-instructions'",
        "  config:",
        "    maxBytes: 65536",
        "",
        "# No memory plugin: a synthesized harness stores and retrieves nothing.",
        "",
        "# Tool surface (default minimal set).",
        "- id: tool-fs",
        "  name: '@deepseek-ai/dsh-tool-fs'",
        "",
        "- id: tool-fs-search",
        "  name: '@deepseek-ai/dsh-tool-fs-search'",
        "  config:",
        "    sampleOverCapGlobResults: false",
        "",
        "- id: tool-ask-user",
        "  name: '@deepseek-ai/dsh-tool-ask-user'",
        "",
        "- id: tool-todo",
        "  name: '@deepseek-ai/dsh-tool-todo'",
        "  config:",
        "    allowParallelInProgress: true",
        "",
    ]
    return "\n".join(lines)
