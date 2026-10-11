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
