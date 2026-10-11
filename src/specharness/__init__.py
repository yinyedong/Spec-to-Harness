"""specharness -- synthesize task-specialized agent harnesses from a description,
an output contract, and one worked example.

Public surface (grows as the port proceeds):

    HarnessSpec          what the user supplies
    WorkedExample        one input/answer pair, used only for selection
    SpecError            raised when the spec cannot drive synthesis

The synthesis, selection, runtime-guard and rendering entry points land in
later phases; importing this package stays cheap and dependency-free.
"""

from __future__ import annotations

from .spec import HarnessSpec, SpecError, WorkedExample, dump_spec, load_spec

__all__ = [
    "HarnessSpec",
    "WorkedExample",
    "SpecError",
    "load_spec",
    "dump_spec",
    "__version__",
]

__version__ = "0.1.0"
