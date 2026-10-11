"""Task-family abstraction for task-set-free harness research.

This package provides a small, dependency-free abstraction shared by all
experimental task families (graphwalks today; OOLONG/MRCR-style families to be
added), implementing the "task profile -> scaled instance sampler + automatic
verifier" pattern described in the research notes.

Only the Python standard library is used, so everything runs offline in the
sandbox. LLM calls are deliberately NOT here: generating prompt *content* for
aggregation families may need an LLM later, but verification/truth is always
computed deterministically from the construction.

See ../README.md for the rationale and how the official GraphWalks card
(semantics) maps onto this code.
"""
