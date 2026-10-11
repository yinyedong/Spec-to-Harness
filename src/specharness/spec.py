"""The synthesizer's input contract: a task description, an output contract, and
at least one answered example.

Design notes
------------
This module exists because the research prototype hard-coded its synthesizer
input as module-level dicts (``DESC[family]`` / ``IO_SCHEMA[family]`` /
``SKELETON[family]``) and therefore could only synthesize for the five task
families it shipped with. ``HarnessSpec`` makes the same input a value the
caller supplies, with no loss of information.

What the synthesizer sees is exactly three things, and the paper's claims are
stated in those terms:

1. ``description``      -- the user's plain-language task description.
2. ``output_contract``  -- exactly what the final deliverable must look like.
3. ``worked_examples``  -- **at least one** input/answer pair.

``input_skeleton`` is optional and carries an *unlabeled* sample input so the
synthesizer can see the shape of the data. It must never contain an answer.

Two fields are deliberately **not** part of the synthesizer input:

* ``worked_examples`` are used for *selection*, never shown to the synthesizer.
  Keeping them out of ``render_spec_text()`` is what makes the synthesis step
  zero-shot, and it is asserted in the tests.
* ``format_fingerprint`` is a runtime guard hint (see ``specharness.guard``).
  It is not part of what the synthesizer is told, because the paper measured
  that *declaring* input variability to the synthesizer does not work.

Why at least one answered example is mandatory
----------------------------------------------
Measured in the paper: selection contributes 0.2667 of the reported pooled
score, and with zero answered examples there is nothing to select on. A spec
without ``worked_examples`` is therefore rejected at construction time rather
than silently producing an unusable bundle.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["WorkedExample", "HarnessSpec", "SpecError", "load_spec", "dump_spec"]

# ---------------------------------------------------------------------------
# Layout of the rendered spec text. These strings are the *original* research
# layout, preserved byte-for-byte so that migrating the five research families
# to HarnessSpec is provably information-preserving (see tools/extract_specs.py
# and tests/test_spec_equivalence.py). Do not "tidy" them.
# ---------------------------------------------------------------------------
CONTRACT_HEADER = "\n\n\u3010\u4ea4\u4ed8\u5951\u7ea6\uff08\u5fc5\u987b\u9075\u5b88\uff09\u3011\n"
INPUT_SAMPLE_HEADER = "\n\n\u3010\u8f93\u5165\u793a\u4f8b\uff08\u65e0\u6807\u6ce8\uff0c\u4ec5\u4f9b\u4e86\u89e3\u8f93\u5165\u957f\u4ec0\u4e48\u6837\uff09\u3011\n"
FORMAT_SKELETON_HEADER = "\n\n\u3010\u8f93\u51fa\u683c\u5f0f\u9aa8\u67b6\uff08\u5c16\u62ec\u53f7\u5185\u662f\u5360\u4f4d\u7b26\uff0c\u4e0d\u662f\u7b54\u6848\uff09\u3011\n"

INPUT_SAMPLE_CHARS = 1500  # original prototype truncation

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class SpecError(ValueError):
    """Raised when a spec is missing information the pipeline cannot invent."""


@dataclass(frozen=True)
class WorkedExample:
    """One input with its known-correct answer.

    Used only for selecting among candidates. Never rendered into the
    synthesizer's prompt.
    """

    input: str
    answer: str

    def __post_init__(self) -> None:
        if not (self.input or "").strip():
            raise SpecError("worked example has an empty input")
        if not (self.answer or "").strip():
            raise SpecError("worked example has an empty answer")

    def to_dict(self) -> Dict[str, str]:
        return {"input": self.input, "answer": self.answer}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "WorkedExample":
        if not isinstance(d, dict):
            raise SpecError("each worked example must be an object with 'input' and 'answer'")
        missing = [k for k in ("input", "answer") if k not in d]
        if missing:
            raise SpecError("worked example missing field(s): %s" % ", ".join(missing))
        return cls(input=str(d["input"]), answer=str(d["answer"]))


@dataclass
class HarnessSpec:
    """Everything the user supplies, and nothing else."""

    name: str
    description: str
    output_contract: str
    worked_examples: List[WorkedExample] = field(default_factory=list)
    input_skeleton: str = ""
    format_skeleton: str = ""
    # Optional runtime guard hint. NOT shown to the synthesizer.
    format_fingerprint: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    # -- validation ---------------------------------------------------------
    def __post_init__(self) -> None:
        self.worked_examples = [
            e if isinstance(e, WorkedExample) else WorkedExample.from_dict(e)
            for e in (self.worked_examples or [])
        ]
        self.validate()

    def validate(self) -> None:
        if not _NAME_RE.match(self.name or ""):
            raise SpecError(
                "name must match %s (letters, digits, dot, dash, underscore)" % _NAME_RE.pattern
            )
        if not (self.description or "").strip():
            raise SpecError("description is empty; the synthesizer needs the task description")
        if not (self.output_contract or "").strip():
            raise SpecError(
                "output_contract is empty; the paper's first measured bottleneck is the "
                "delivery contract, so it cannot be omitted"
            )
        if not self.worked_examples:
            raise SpecError(
                "at least one worked example is required: selection accounts for 0.2667 of "
                "the reported pooled score and cannot run without an answered example"
            )
        # Braces other than the carrier's own slots would collide with template
        # substitution. The original prototype rejected them (M3_META rule 6).
        for label, text in (("description", self.description),
                            ("output_contract", self.output_contract),
                            ("input_skeleton", self.input_skeleton),
                            ("format_skeleton", self.format_skeleton)):
            if "{" in text or "}" in text:
                raise SpecError(
                    "%s contains a brace; braces are reserved for carrier slots "
                    "({input}, {s1}, ...)" % label
                )

    # -- what the synthesizer is told ---------------------------------------
    def render_spec_text(self) -> str:
        """The task specification handed to the synthesizer.

        Reproduces the research prototype's layout exactly. Contains the
        description, the output contract, an unlabeled input sample and the
        format skeleton -- and deliberately **no answers**.
        """
        parts = [self.description, CONTRACT_HEADER, self.output_contract]
        if self.input_skeleton:
            parts += [INPUT_SAMPLE_HEADER, self.input_skeleton[:INPUT_SAMPLE_CHARS]]
        if self.format_skeleton:
            parts += [FORMAT_SKELETON_HEADER, self.format_skeleton]
        return "".join(parts)

    def render_contract_line(self) -> str:
        """A one-line restatement of the contract, for ``output_contract`` in
        prompt-state bundles and for human-facing logs."""
        first = (self.output_contract or "").strip().splitlines()
        return first[0] if first else ""

    # -- identity -----------------------------------------------------------
    def digest(self) -> str:
        """Stable hash of everything that affects synthesis.

        ``format_fingerprint`` is excluded: it is a runtime guard hint and must
        not change what the synthesizer was asked to do.
        """
        payload = {
            "name": self.name,
            "description": self.description,
            "output_contract": self.output_contract,
            "input_skeleton": self.input_skeleton,
            "format_skeleton": self.format_skeleton,
            "worked_examples": [e.to_dict() for e in self.worked_examples],
        }
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    # -- (de)serialization --------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "output_contract": self.output_contract,
            "worked_examples": [e.to_dict() for e in self.worked_examples],
        }
        if self.input_skeleton:
            d["input_skeleton"] = self.input_skeleton
        if self.format_skeleton:
            d["format_skeleton"] = self.format_skeleton
        if self.format_fingerprint:
            d["format_fingerprint"] = self.format_fingerprint
        if self.extra:
            d["extra"] = self.extra
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "HarnessSpec":
        if not isinstance(d, dict):
            raise SpecError("spec must be an object")
        unknown = set(d) - {
            "name", "description", "output_contract", "worked_examples",
            "input_skeleton", "format_skeleton", "format_fingerprint", "extra",
        }
        if unknown:
            raise SpecError("unknown spec field(s): %s" % ", ".join(sorted(unknown)))
        missing = [k for k in ("name", "description", "output_contract", "worked_examples")
                   if k not in d]
        if missing:
            raise SpecError("spec missing required field(s): %s" % ", ".join(missing))
        return cls(
            name=str(d["name"]),
            description=str(d["description"]),
            output_contract=str(d["output_contract"]),
            worked_examples=[WorkedExample.from_dict(x) for x in d["worked_examples"]],
            input_skeleton=str(d.get("input_skeleton") or ""),
            format_skeleton=str(d.get("format_skeleton") or ""),
            format_fingerprint=(str(d["format_fingerprint"])
                                if d.get("format_fingerprint") else None),
            extra=dict(d.get("extra") or {}),
        )

    @classmethod
    def load(cls, path: "str | Path") -> "HarnessSpec":
        """Load a spec from ``.json`` (canonical, stdlib-only) or ``.yaml``.

        YAML requires the optional ``PyYAML`` dependency; when it is missing the
        error says so instead of silently reading the file as something else.
        """
        p = Path(path)
        text = p.read_text(encoding="utf-8")
        suffix = p.suffix.lower()
        if suffix in (".yaml", ".yml"):
            try:
                import yaml  # type: ignore
            except ImportError as exc:  # pragma: no cover - depends on env
                raise SpecError(
                    "reading %s needs PyYAML; either install specharness[yaml] or "
                    "use the canonical .json form" % p.name
                ) from exc
            data = yaml.safe_load(text)
        else:
            data = json.loads(text)
        return cls.from_dict(data)

    def save(self, path: "str | Path") -> None:
        """Write the canonical JSON form. Always UTF-8, always sorted-last."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def load_spec(path: "str | Path") -> HarnessSpec:
    return HarnessSpec.load(path)


def dump_spec(spec: HarnessSpec, path: "str | Path") -> None:
    spec.save(path)
