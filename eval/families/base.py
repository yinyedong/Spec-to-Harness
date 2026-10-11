"""Core interfaces: TaskProfile / TaskFamily / verifier protocol.

Design notes (see research notes, section "cross-points"):
- A *task profile* is the explicit, factorized description of a task family:
  core operator, verifier type, scale axis + budget tiers, answer form.
- A *task family* can, given a profile, sample an arbitrary number of
  *length-scaled, logically-isomorphic* instances (short versions are cheap to
  run; long versions are held out for final evaluation).
- Every instance carries its deterministic ground truth, so any new instance
  can be scored without labels (this is what unblocks task-set-free harness
  search).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ---- Verifier kinds (H3 in the design doc) --------------------------------
DETERMINISTIC = "deterministic"            # graphwalks: exact/F1 on computed sets
CONSTRUCTED_LABEL = "constructed-label"    # OOLONG: LLM content + known labels
RUBRIC_JUDGE = "rubric-judge"              # Putnam-like: rubric + LLM-as-judge


@dataclass
class TaskProfile:
    """Explicit, factorized description of one task family."""

    family: str                      # e.g. "graphwalks"
    core_operator: str               # e.g. "bfs-depth" | "parents" | "aggregate"
    verifier_type: str               # DETERMINISTIC | CONSTRUCTED_LABEL | RUBRIC_JUDGE
    scale_axis: str                  # what grows: "num_edges" | "num_items" | "window_tokens"
    scale_budget: str                # tier label the instance was drawn at: short|medium|long
    answer_form: str                 # "node-set" | "label" | "text-snippet" ...
    answer_dtype: str = "list[str]"  # how answer compares
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "family": self.family,
            "core_operator": self.core_operator,
            "verifier_type": self.verifier_type,
            "scale_axis": self.scale_axis,
            "scale_budget": self.scale_budget,
            "answer_form": self.answer_form,
            "answer_dtype": self.answer_dtype,
            "extra": self.extra,
        }


@dataclass
class TaskInstance:
    """One concrete sample: prompt text + deterministic truth + provenance."""

    profile: TaskProfile
    prompt: str                      # what is sent to the model as user message
    answer: List[str]                # ground-truth answer (canonical form)
    prompt_chars: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)  # generator provenance

    def to_dict(self) -> Dict[str, Any]:
        return {
            "profile": self.profile.to_dict(),
            "prompt": self.prompt,
            "answer": self.answer,
            "prompt_chars": self.prompt_chars or len(self.prompt),
            "meta": self.meta,
        }


class Verifier:
    """Protocol: score a raw model response against the deterministic truth."""

    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        """Return {'score': float, 'detail': dict} in [0,1]; 1 = perfect."""
        raise NotImplementedError
