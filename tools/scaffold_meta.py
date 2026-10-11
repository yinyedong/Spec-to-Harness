"""Create the small GitHub-facing metadata files and clean the tree.

Run once from the repository root. Idempotent: existing files are left alone
unless --force is given.
"""
import argparse
import io
import os
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

FILES = {}

FILES["CITATION.cff"] = """\
cff-version: 1.2.0
message: "If you use this software, please cite the paper it implements."
title: "specharness"
abstract: >-
  Synthesize a task-specialized agent harness from a task description, an output
  contract, and one answered example. No labeled task set, no training, no search.
type: software
license: MIT
authors:
  - family-names: "Bai"
    given-names: "Xiangyu"
    email: "25331055@bjtu.edu.cn"
    affiliation: "Beijing Jiaotong University"
repository-code: "https://github.com/PLACEHOLDER/spec-to-harness"
keywords:
  - agent harness
  - prompt optimization
  - zero-shot
  - llm
preferred-citation:
  type: article
  title: >-
    Spec-to-Harness: Synthesizing Task-Specialized Agent Harnesses from a
    Description, an Output Contract, and One Worked Example
  authors:
    - family-names: "Bai"
      given-names: "Xiangyu"
  year: 2026
  journal: "arXiv preprint"
  url: "https://arxiv.org/abs/PLACEHOLDER"
"""

FILES["CHANGELOG.md"] = """\
# Changelog

All notable changes to this project are recorded here.
This project follows [Semantic Versioning](https://semver.org/).

## [0.1.0] - unreleased

First public version.

### Added
- Chat-box intake: a labelled `#harness` block is parsed into a `HarnessSpec`,
  so no JSON has to be written by hand. Chinese and English labels both work.
- Two carriers: `prompt-state` (a declarative multi-stage prompt program) and
  `code-state` (`solve(task_input: str) -> str`, run in a restricted sandbox).
- Synthesis of 12 candidates from one prompt, with one repair turn per candidate
  that fails to parse, then selection on the user's answered example.
- A label-free runtime guard that fires only when the harness returns an empty
  answer set. It has no access to ground truth by construction.
- DSH renderer producing a discoverable agent preset. No DSH plugin or npm
  package is required: synthesized harnesses carry no memory.
- Offline test suite (no API key needed) including an end-to-end pipeline test.
- `tools/extract_specs.py`, which proves the five research task families migrate
  byte-for-byte, and `tools/dump_prompts.py`, which proves the "with principles"
  arm is the base instruction plus an insertion.

### Notes
- The core has no third-party dependencies. PyYAML is optional, for `.yaml` specs.
- Credentials are read from the environment only. Nothing in this repository
  searches for a key file.
"""

FILES[".github/workflows/ci.yml"] = """\
name: ci

on:
  push:
  pull_request:

jobs:
  test:
    runs-on: ${{ matrix.os }}
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
        python-version: ["3.10", "3.12"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
      - name: Install
        run: |
          python -m pip install --upgrade pip
          python -m pip install -e .
          python -m pip install pytest
      - name: Test (offline; no API key required)
        run: python -m pytest tests/ -q
      - name: CLI smoke test
        run: |
          python -m specharness --version
          python -m specharness presets-root
"""

FILES["docs/quickstart.md"] = """\
# Quickstart

## 1. Install

```powershell
git clone <this repo>
cd spec-to-harness
./install.ps1
```

The installer does three things: pip-installs the package, copies the skill into
`$DSH_HOME/skills/specharness`, and reports whether your API key is set.

## 2. Set your key

You supply your own key. Set it in your shell, never in a file in this repo:

```powershell
[Environment]::SetEnvironmentVariable("SPECHARNESS_LLM_KEY","<your key>","User")
```

Open a new terminal afterwards so the variable is visible.

## 3. Ask for a harness

Open a **new blank session** in DeepSeek Harness and type a `#harness` block:

```
#harness
name: my_task
task: 用一两句话说明这个任务要做什么
contract: 用一句话说明最终答案必须长什么样
example input:
  一条真实的输入（可以多行）
example answer: 这条输入对应的正确答案
```

The assistant writes the spec, synthesizes twelve candidates, and picks one on
your example. It then registers a preset.

## 4. Use the preset

**Open a new blank session** and select the preset by name. DSH only allows
switching presets in a blank session; an existing conversation reports
`agent-preset-locked`.

## If the preset does not appear

DeepSeek Harness **drops an unhealthy preset silently** — a malformed
`agent.cordis.yml` does not raise an error, the row just never shows up. Before
assuming discovery is broken, validate what was written:

```bash
specharness doctor --preset <preset-id>
```

That checks the preset's shape and tells you which check failed.
"""

FILES["docs/design-notes.md"] = """\
# Design notes

Decisions that are not obvious from the code, and the measurements behind them.

## The intake format is not JSON on purpose

The first design asked the user to author `spec.json`. That is a bad fit: the
user is already in a chat box, and JSON needs quoting and escaping, has no
comments, and breaks on a stray brace. The labelled block needs none of that, and
its parse errors are written for a human. `--spec` still exists for people who
prefer files.

## Selection needs an answered example, so it is mandatory

Selection accounts for a large share of the reported score, and it runs on
answered examples. With zero examples there is nothing to select on, so
`HarnessSpec` refuses to construct and says why. One example is usually enough.
The intake error quotes the measured number rather than just refusing, because
"why can't I skip this" is the first question a user asks.

## All twelve candidates are kept

The best candidate changes when the selection examples change. Keeping the
losers means the user can re-select on a new example without paying for a fresh
synthesis run.

## It is sampling, not search

The twelve candidates are byte-identical requests at `temperature=0`; the
diversity comes from server-side nondeterminism. The documentation and the
preset's `trust_notes` both say so, because calling this "search" would imply a
mechanism that does not exist.

## The guard is label-free, and that is enforced by a test

The research prototype's first trigger compared against the gold answer. That is
undisclosed at runtime and unusable in production. `Runtime` therefore has no
parameter that accepts ground truth, and a test asserts that by inspecting the
signature. The trigger sees only the artifact's own output.

## The guard is conservative because false fires are expensive

Measured: a 17.4% false-fire rate, and each false fire rewrites a parser that was
already correct, which cost more recovery than it bought. So the guard fires on
exactly one signal -- an empty answer set -- and nothing else. Turning it off is
allowed and leaves a trace in the preset.

## `prefix`/`suffix`, never `text`

The DSH `dsh-persona` config schema changed to require `prefix`. A preset
rendered with `text` mounts with a missing-field rejection. This is a recorded
real-world failure from the adapter this renderer is modelled on.

## No memory plugin

DSH's other renderer injects a memory plugin when `form == "memory-system"`. A
synthesized harness stores and retrieves nothing, so it uses `form:
"agent-harness"` and the user installs **no extra npm package**. This is why the
renderer is self-contained instead of shelling out to that project.

## The core has no dependencies

Stdlib only, so it runs offline and inside sandboxes. YAML is optional and its
absence produces an actionable error rather than a silent misread.
"""

FILES["docs/limits.md"] = """\
# Limits

Measured results, not hedges. Every preset's `harness.json` records these in
`trust_notes` so they travel with the artifact.

| Limit | What it means for you |
|---|---|
| **Failure is mostly silent** | Of 1051 failing instances in the authors' measurement, only **6.0%** raised a detectable error. A wrong answer usually looks like a normal one. You cannot rely on the harness telling you it failed. |
| **One glyph can break a code-state harness** | Changing `->` to `=>` took a measured harness from **1.0000 to 0.1200**, with no error raised: it degenerated into returning the empty set, which happened to equal the family's empty-answer rate. |
| **The guard catches one thing** | It fires only when the harness returns an **empty answer set**, and it never reads the expected answer. It does **not** catch a confidently wrong, non-empty answer. |
| **Spurious repairs hurt** | The guard's false-fire rate is **17.4%**; each false fire rewrites a parser that was already correct. That is why it is narrow. |
| **Declaring variability does not work** | Telling the synthesizer "inputs may vary" changed a comment, not the code. There is no such option here on purpose. Re-synthesize on the new input form instead. |
| **Selection is not evaluation** | The harness was selected on the examples you gave. That is not a held-out evaluation and this project does not claim one. |
| **Presets switch only in blank sessions** | An existing conversation returns `agent-preset-locked`. |
| **Unhealthy presets are dropped silently** | DSH does not tell you a preset failed its health check; the row simply does not appear. Use `specharness doctor`. |
| **The sandbox is not a security boundary** | It restricts imports, prunes builtins, and caps time and output. That defends against a model that made a mistake. It is not isolation against a determined attacker. |

## What is not tested

The end-to-end flow is tested offline with a stub backend, which exercises the
synthesis loop, selection, the bundle format, the guard and the renderer. What
that does **not** cover:

* Real model output quality (that is the paper's subject, not this repository's).
* Whether a freshly written preset appears without restarting DeepSeek Harness.
  Discovery is an on-demand scan with no cache in the module that implements it,
  so it should -- but this has not been observed on a running host.
* Mounting the preset inside DSH. The renderer mirrors a configuration that was
  verified end-to-end in the adapter this project is modelled on, including the
  `prefix`/`suffix` schema fix, but this repository has not itself mounted one.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    made, kept = [], []
    for rel, body in FILES.items():
        p = REPO / rel
        if p.exists() and not args.force:
            kept.append(rel)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8", newline="\n")
        made.append(rel)

    # `eval/` must be importable for the evaluation kit to be usable.
    init = REPO / "eval" / "__init__.py"
    if not init.exists():
        init.write_text('"""Evaluation kit: task-family generators and verifiers."""\n',
                        encoding="utf-8", newline="\n")
        made.append("eval/__init__.py")

    # Remove directories that the final layout does not use.
    removed = []
    for rel in ("renderers", "eval/suites", "src/specharness/carriers",
                "src/specharness/backends"):
        d = REPO / rel
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            removed.append(rel)
    for rel in ("build", "dist"):
        d = REPO / rel
        if d.is_dir():
            shutil.rmtree(d)
            removed.append(rel)

    print("created :", ", ".join(made) or "(none)")
    print("kept    :", ", ".join(kept) or "(none)")
    print("removed :", ", ".join(removed) or "(none)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
