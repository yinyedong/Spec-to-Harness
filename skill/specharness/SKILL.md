---
name: specharness
description: Synthesize a task-specialized agent harness from a task description, an output contract and one answered example, then register it as a DeepSeek Harness preset. Use when the user wants a harness/preset tuned to a specific task, or types a `#harness` block, or asks to "make a harness", "做一个 harness", "生成预设", "定制 agent 预设".
---

# specharness — synthesize a harness from what the user typed

The user does **not** write JSON. They type a labelled block into the chat box.
You turn it into a spec, synthesize, and register a preset.

## 1. Recognise the request

A harness request is a message containing a line that is exactly one of
`#harness` / `:::specharness` / `:::harness`, followed by labelled fields.

If the user asks for a harness **in prose without the block**, do not guess their
contract or invent an example. Ask for the missing pieces and show them the
template verbatim:

```
#harness
name: my_task
task: 用一两句话说明这个任务要做什么
contract: 用一句话说明最终答案必须长什么样，例如「最后一行必须是 Final Answer: [...]」
example input:
  把一条真实的输入粘在这里（可以多行）
example answer: 把这条输入对应的正确答案写在这里
```

**At least one `example input:` / `example answer:` pair is required.** Say why
rather than just refusing: selection among the candidates runs on answered
examples and accounts for a large share of the final quality, so with zero
examples there is nothing to choose on. Ask for one real example from the user's
own task — not a made-up one. If you have to invent the example, the harness is
being tuned to your invention, not to their task.

## 2. Collect the block

Write exactly what the user typed (the block, with surrounding chat removed) to a
temporary file, then pipe it in:

```bash
specharness synth --stdin --carrier <carrier> --out .specharness/<name> --lang <en|zh>
```

* `--stdin` reads the labelled block. Do not rewrite it into JSON.
* `--carrier prompt-state` — a declarative multi-stage prompt program. Use this
  unless the user's task is algorithmic and exactly checkable.
* `--carrier code-state` — a Python program `solve(task_input) -> str`. Use it for
  parsing-heavy or purely computational tasks; it can be far cheaper (often
  **zero** model calls) and exact, **but it fails silently** when the input's
  surface form changes. Warn the user about that when you choose it.
* `--lang` should match the language the user wrote the block in.
* Requires `SPECHARNESS_LLM_KEY` in the environment. If it is missing, say so and
  stop — never ask the user to paste a key into the chat.

Add `--n 12` explicitly if you want the default stated. Do not silently lower it:
more candidates only help up to a point, and the default is what the method was
measured at.

## 3. Report honestly

The command prints a JSON summary and progress on stderr. Report to the user:

* which candidate was selected and its score **on their example**;
* how many of the candidates were usable;
* that the candidates are **12 samples of one prompt**, i.e. best-of-N, not a
  search — do not describe it as searching or evolving;
* **the tie count, whenever there is one, and never as a passing remark.** The
  command prints how many candidates scored identically. If it is a large
  fraction (say 9 of 12), the selection was arbitrary among them, and any rule
  your examples never exercise is unverified for the candidate that was chosen.
  Say that plainly, then name the rule you suspect is untested -- a tie in a
  sort, a category that must be excluded, a format variant -- and offer a
  concrete example that would exercise it. Do not present a tied pick as a
  meaningful choice.

## 4. Register the preset

```bash
specharness render dsh --bundle .specharness/<name> --id <lowercase-id> \
    --name "<display name>" --description "<one line>"
```

Read the command's JSON output first, then tell the user what it means.

**If `host` is `desktop` and `registered` is true** — the normal case on the
desktop build — the preset was declared in the profile's `cordis.patch.yml`. Say,
in their language:

> 预设已注册。**请重启 DeepSeek Harness**，然后**新开一个空白会话**，在预设列表里选择「<display name>」。

Both halves are required and neither is optional:

* **Restart.** The desktop build reads its preset roster from the profile config
  at startup, so a preset added while it is running is not there yet.
* **A new blank session.** DSH only allows switching presets in a blank session;
  an existing conversation returns `agent-preset-locked`. Do not tell them to
  "refresh the page".

**If `host` is `directory`**, no desktop profile was found. Tell them the preset
was written to the user preset directory, and that if their build does not list
it, that build declares presets elsewhere — and ask them to report back.

**If the output carries `desktop.error`**, registration failed. Say so plainly
with the error, and state that the directory copy alone will NOT make the preset
appear on the desktop build. Do not tell the user it worked.

## 5. State the limits once, at the point of use

Say this when handing over, briefly and without hedging:

* **Failure is mostly silent.** In the authors' measurement only 6.0% of failures
  raised a detectable error. A wrong answer usually looks like a normal answer.
* **A change in the input's surface form can break a code-state harness without
  any error** — the measured case went from a perfect score to near-zero after a
  single arrow glyph changed. If inputs will vary, re-run synthesis on the new
  form instead of assuming it still works.
* **The runtime guard only catches one thing**: an empty answer set. It is on by
  default and never looks at the expected answer. It does not detect a
  confidently wrong non-empty answer.

Do not bury these. The preset's `harness.json` records them in `trust_notes` as
well, so they travel with the artifact.

## 6. Do not

* Do not hand-edit `agent.cordis.yml` to "improve" the harness. Regenerate from a
  corrected block instead — a hand-edited preset no longer matches the harness
  that was measured.
* Do not reuse a bundle with a different block. `specharness validate --bundle X
  --spec Y` catches the mismatch; if it reports one, re-synthesize.
* Do not lower `--n` to save time without telling the user.
* Do not claim the harness was evaluated. It was selected on the examples the
  user gave. That is all.
