# specharness

Synthesize a **task-specialized agent harness** from three things you already
have: a task description, an output contract, and **one** answered example.

No labeled task set. No training. No search. The synthesizer never sees an answer
— the one example is used only to choose among candidates.

This implements the method from *Spec-to-Harness: Synthesizing Task-Specialized
Agent Harnesses from a Description, an Output Contract, and One Worked Example*.
It targets **DeepSeek Harness** first: the output is an agent preset you can pick
in a new session.

## What it actually does

```
you type a #harness block in the DeepSeek Harness chat box
        │
        ▼   specharness synth --stdin
12 candidates sampled from ONE prompt (temperature=0)      <- best-of-N, not search
        │
        ▼   select on your answered example
bundle/  (the winner + all 12, kept so you can re-select without paying again)
        │
        ▼   specharness render dsh
$DSH_HOME/.agent-presets/<id>/   preset.yml + agent.cordis.yml + harness.json
        │
        ▼
open a NEW BLANK session → the preset is in the list
```

## Install

```powershell
git clone <this repo>
cd spec-to-harness
./install.ps1
```

The installer pip-installs the package, copies the skill into
`$DSH_HOME/skills/specharness`, and checks for your API key.

**You supply your own key.** Set it in your shell — never in a file in this repo:

```powershell
[Environment]::SetEnvironmentVariable("SPECHARNESS_LLM_KEY","<your key>","User")
```

No key is needed for the test suite; it runs fully offline.

## Use

In DeepSeek Harness, open a **new blank session** and type:

```
帮我做一个 harness。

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
```

The skill takes it from there: writes the spec, synthesizes, and registers the
preset. Then **open a new blank session** and pick the preset by name.

Labels work in Chinese or English (`task:`/`任务：`, `contract:`/`交付契约：`,
`example input:`/`示例输入：`). Multi-line values are written by leaving the value
empty and indenting on the following lines.

### Why not a JSON file

A hand-written `spec.json` needs quoting and escaping, has no comments, and dies
on a stray brace. The block above is typed directly in the chat box with no
escaping, and its parse errors are written for a human. If you prefer files,
`specharness synth --spec spec.json` still works.

### The example is not optional

Selection accounts for a large share of the final quality, and it runs on your
answered example. With zero examples there is nothing to select on. One is
usually enough — the paper measures that a single answered example reaches 94.8%
of the selection ceiling.

## The two carriers

| | `prompt-state` | `code-state` |
|---|---|---|
| what it is | a declarative prompt program (≤4 stages) | a Python program `solve(task_input) -> str` |
| cost | one model call per stage | often **zero** model calls |
| accuracy | good | exact when it works |
| failure mode | degrades gracefully | **fails silently** |

Choose `--carrier code-state` for parsing-heavy or purely computational tasks,
and tell your users about the failure mode: a change in the input's surface form
can drop a perfect score to near zero **without raising any error**.

## Limits — read these before trusting it

These are measured results from the paper, not hedges. They are also written into
every preset's `harness.json` under `trust_notes`, so they travel with the
artifact.

| | |
|---|---|
| **Failure is mostly silent** | Of 1051 failing instances, only **6.0%** raised a detectable error. A wrong answer usually looks like a normal one. |
| **One glyph can break a code-state harness** | Changing `->` to `=>` took a measured harness from **1.0000 to 0.1200**, with no error raised — it degenerated into returning the empty set. |
| **The guard catches one thing** | It fires only when the harness returns an **empty answer set**, and it never reads the expected answer. It does **not** catch a confidently wrong non-empty answer. |
| **Spurious repairs hurt** | The guard's false-fire rate is **17.4%**, and a false fire rewrites a parser that was already correct. That is why it is conservative. |
| **Declaring variability does not work** | Telling the synthesizer "inputs may vary" changed a comment, not the code. There is no such option here on purpose — only runtime detection. |
| **Presets switch only in blank sessions** | An existing conversation returns `agent-preset-locked`. |

## CLI

```bash
specharness synth --stdin --carrier prompt-state --out .specharness/my-task
specharness synth --spec spec.json --n 12 --judge default
specharness render dsh --bundle .specharness/my-task --id my-task --name "我的任务"
specharness validate --bundle .specharness/my-task --spec spec.json
specharness presets-root
```

Exit codes: `2` bad input block/spec, `3` synthesis failed, `4` backend error,
`5` file not found.

## Development

```bash
python -m pytest tests/            # offline, no API key needed
```

The core has **no third-party dependencies**. `PyYAML` is optional (only for
`.yaml` specs); JSON is the canonical form.

Two migration tools keep the implementation honest against the research
prototype:

```bash
python tools/extract_specs.py --research <research checkout>   # asserts byte-for-byte equality
python tools/dump_prompts.py  --research <research checkout>   # extracts the meta-instructions
```

`extract_specs.py` fails loudly if a spec no longer renders exactly what the
prototype rendered, and `dump_prompts.py` asserts that the "with principles"
arm is the base instruction plus an insertion — which is the paper's ablation.

## Layout

```
src/specharness/      spec, intake, carriers, sandbox, synth, runtime, render, cli
skill/specharness/    SKILL.md -- what the agent follows
eval/families/        task-family generators + verifiers (evaluation kit)
tests/                offline; includes an end-to-end pipeline test
tools/                research-migration and equivalence tools
examples/             a spec per task family, generated from the prototype
```

## Not a security boundary

The code-state sandbox restricts imports, prunes builtins, caps wall-clock time
and caps output size. That defends against **a model that made a mistake**, which
is the actual risk here. It is not isolation against a determined attacker — run
untrusted code in a real container if that is your threat model.

## License

MIT. See [LICENSE](LICENSE).
