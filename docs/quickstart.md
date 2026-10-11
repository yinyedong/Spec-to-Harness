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
