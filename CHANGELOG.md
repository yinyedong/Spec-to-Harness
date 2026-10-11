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
