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


## A resolved case: the preset that never appeared

The first real preset this project produced did not appear in DeepSeek Harness,
and restarting did not help. The cause was found and fixed; it is recorded here
because the failure mode is invisible by construction.

**What happened.** A synthesized harness's stage templates contain `{input}`
and `{sN}` slots, and the renderer copied them into the persona verbatim. DSH
interpolates `{...}` in a persona as a *variable reference* and **raises** on
any name it does not recognise. The preset therefore failed DSH's discovery-time
health check, and DSH **drops an unhealthy preset silently** -- no error, no log
line the user can see, the row just never appears.

**Why the reference configuration worked.** The other presets in the roster use
`{{input}}` and `{{cwd}}` -- double braces, which is DSH's legal spelling.
Single braces are reserved for interpolation and must be legal variable names.

**The fix.** A persona now rewrites `{input}` to `{{input}}` (which is also
semantically right: the user's message is the input) and turns `{sN}` into
prose, since DSH has no stage variables at all. `guard_braces` then refuses to
emit a persona containing any remaining single-brace token, so the failure cannot
recur silently.

**The lesson for doctor.** The first version of `specharness doctor` checked
that the persona used `prefix`/`suffix` and missed the braces entirely, so it
reported the broken preset as healthy. It now checks brace legality, and there is
a test that breaks a preset the way the real bug did and requires a non-zero exit.

**Still not observed.** Whether a *valid* new preset appears without restarting
DSH. Discovery is an on-demand scan with no cache in the module that implements
it, so it should, and the skill catalog itself was observed to refresh live --
but a preset appearing in the list without a restart has not been watched.


## The real reason the first preset never appeared (and a correction)

An earlier version of this file blamed DSH's persona brace interpolation. **That
was wrong**, and the correction matters more than the original claim.

**What was actually wrong.** The desktop build of DeepSeek Harness does not
discover presets by scanning `/.agent-presets` at all -- that is the
web/hosted variant's mechanism. The desktop roster is **declared** in the
profile's `cordis.patch.yml`, one `@deepseek-ai/dsh-agent-preset` insert block
per preset::

    ~/.dsh/profiles/desktop/cordis.patch.yml

Writing a preset directory therefore succeeds, validates, and changes nothing
visible. `specharness doctor` reported it healthy because it was healthy -- it
was simply in a place the running host never reads.

**How the brace theory was falsified.** The desktop profile lists four presets,
and one of them (`mh-trained`) carries `{examples_section}`, `{input}` and
`{"reasoning": ...}` -- single braces -- and shows up fine. So single braces are
not, by themselves, a rejection.

**What survived.** `as_artifact` still emits `{{input}}` rather than
`{input}`. That is kept for a different reason: `{{input}}` is DSH's real
variable and is semantically correct for a persona, and `guard_braces` still
prevents emitting a persona with unresolvable slots. The *justification* changed
from "DSH will drop it" to "this is the correct spelling"; the code did not.

**The lesson.** `doctor` checked the preset against DSH's *documented* preset
shape and never asked *which* DSH was running. A validation that cannot tell you
the artifact is in the wrong place is not a validation. `tools/register_desktop_preset.py`
now performs the desktop registration, and the checker should be extended to
report which host variant it believes it is validating for.
