"""Register a synthesized preset with the DESKTOP DeepSeek Harness.

Why this is not a directory copy
--------------------------------
The desktop app does not discover presets by scanning ``$DSH_HOME/.agent-presets``
-- that is the web/hosted variant's mechanism. The desktop roster is declared in
the profile's ``cordis.patch.yml`` as a ``@deepseek-ai/dsh-agent-preset`` insert
block per preset. Writing a directory therefore succeeds and changes nothing
visible, which is exactly the confusion this script exists to remove.

What it does
------------
Clones the plugin assembly of an existing, known-working preset declaration in
that file (so the tool surface matches what the user already runs), swaps in the
synthesized persona, and appends a new insert block. The file is backed up first
and the edit is additive, so it can be undone by deleting the appended block.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_PATCH = Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")) / "profiles" / "desktop" / "cordis.patch.yml"


def yaml_block(text: str, indent: str) -> str:
    """Render as a folded block scalar body, matching the file's own style."""
    out = []
    for line in text.splitlines():
        out.append(indent + line if line.strip() else indent.rstrip())
    return "\n".join(out)


def extract_template(lines, donor_id):
    """Return the lines of the donor preset's insert block."""
    # A block starts at "- insert:" and ends before the next top-level "- " item.
    starts = [i for i, l in enumerate(lines) if l.rstrip() == "- insert:"]
    for si, s in enumerate(starts):
        end = starts[si + 1] if si + 1 < len(starts) else len(lines)
        chunk = lines[s:end]
        if any(("id: %s" % donor_id) == l.strip() for l in chunk):
            return s, end, chunk
    raise SystemExit("donor preset %r not found in the patch file" % donor_id)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--patch", default=str(DEFAULT_PATCH))
    ap.add_argument("--persona-file", required=True,
                    help="file containing the harness persona text")
    ap.add_argument("--id", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--description", default="Synthesized harness")
    ap.add_argument("--donor", default="tsf-terse",
                    help="existing preset whose plugin assembly is cloned")
    ap.add_argument("--order", type=int, default=60)
    ap.add_argument("--dry-run", metavar="OUTFILE",
                    help="write the patched file here instead of editing in place")
    args = ap.parse_args()

    patch = Path(args.patch)
    if not patch.is_file():
        raise SystemExit("patch file not found: %s" % patch)

    text = patch.read_text(encoding="utf-8")
    if ("id: %s" % args.id) in text:
        raise SystemExit("preset id %r is already declared in %s" % (args.id, patch))

    lines = text.splitlines()
    start, end, chunk = extract_template(lines, args.donor)

    # Reuse the donor's plugin assembly verbatim. The identity fields and the
    # persona are rewritten in the second pass, below, where quoting is easier;
    # anything else would be guessing at a configuration already known to mount.
    out = []
    for l in chunk:
        # The loader row id is the line - id: preset-<donor>; note the
        # leading dash, which an startswith("id: preset-") test misses and
        # which would otherwise collide with the donor's own row.
        if "id: preset-" in l:
            out.append("    - id: preset-%s" % args.id)
        else:
            out.append(l)

    # Second pass: identity + persona, done on the joined text so quoting is easy.
    body = "\n".join(out)
    body = body.replace("        id: %s" % args.donor, "        id: %s" % args.id, 1)
    body = re.sub(r'(?m)^        name: ".*"$',
                  '        name: %s' % _q(args.name), body, count=1)
    body = re.sub(r'(?m)^        description: ".*"$',
                  '        description: %s' % _q(args.description), body, count=1)
    body = re.sub(r'(?m)^        order: \d+$', '        order: %d' % args.order, body, count=1)

    persona = Path(args.persona_file).read_text(encoding="utf-8").strip()
    # Replace the donor's persona prefix value with ours, keeping `prefix: >-`.
    m = re.search(r"(?m)^(\s+)prefix: [|>]-?\n", body)
    if not m:
        raise SystemExit("could not find the persona prefix in the donor block")
    indent = m.group(1)
    after = body[m.end():]
    # The prefix ends at the next key at the same indent level.
    stop = re.search(r"(?m)^%s(?!\s)" % re.escape(indent), after)
    tail = after[stop.start():] if stop else ""
    body = body[:m.end()] + yaml_block(persona, indent + "  ") + "\n" + tail

    # NOTE: the donor's memory plugin group is kept deliberately. Removing a
    # nested YAML block with a regex proved unreliable (it left a dangling
    # memoryFile reference), and the plugin is already installed and in use by
    # the donor preset, so keeping it is the change that is known to mount. A
    # synthesized harness simply never calls the memory tools.

    new_text = text.rstrip("\n") + "\n\n" + body.rstrip("\n") + "\n"

    if args.dry_run:
        out = Path(args.dry_run)
        out.write_text(new_text, encoding="utf-8")
        print("dry-run written to %s (%d lines, was %d)"
              % (out, new_text.count(chr(10)), text.count(chr(10))))
        print("appended block starts at line", new_text.count(chr(10)) - body.count(chr(10)))
        return 0

    backup = patch.with_suffix(".yml.bak-%s" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    shutil.copyfile(patch, backup)
    patch.write_text(new_text, encoding="utf-8")
    print("backup : %s" % backup)
    print("patched: %s" % patch)
    print("added  : preset %r (%s)" % (args.id, args.name))
    print()
    print("Undo: delete the appended `- insert:` block, or restore the backup.")
    return 0


def _q(s: str) -> str:
    return '"%s"' % s.replace('"', '\\"')


if __name__ == "__main__":
    raise SystemExit(main())
