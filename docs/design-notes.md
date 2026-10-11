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
