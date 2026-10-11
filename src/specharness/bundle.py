"""The portable artifact: a synthesized harness plus everything needed to
reproduce or re-select it.

Design decisions worth stating, because they are consequences of the paper's
measurements rather than conveniences:

* **All twelve candidates are kept**, not just the winner. The cross-seed
  measurement showed the best candidate changes when the selection examples
  change, so discarding the losers would force a fresh (paid) synthesis run to
  re-select.
* **The spec digest is recorded**, so a bundle can be checked against the spec it
  came from. A bundle whose digest does not match the current spec is flagged,
  not silently reused.
* **The guard state is recorded.** The runtime guard fires on a label-free
  signal; whether it was on when a bundle was produced is part of the claim
  about that bundle.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["Candidate", "HarnessBundle"]

BUNDLE_VERSION = 1


@dataclass
class Candidate:
    """One synthesized harness, with its provenance and its selection score."""

    candidate_id: str
    raw: str
    parsed_ok: bool
    error: str = ""
    repaired: bool = False
    dev_scores: List[float] = field(default_factory=list)
    fingerprint: str = ""

    @property
    def dev_score(self) -> Optional[float]:
        return (sum(self.dev_scores) / len(self.dev_scores)) if self.dev_scores else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "raw": self.raw,
            "parsed_ok": self.parsed_ok,
            "error": self.error,
            "repaired": self.repaired,
            "dev_scores": self.dev_scores,
            "dev_score": self.dev_score,
            "fingerprint": self.fingerprint[:120],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Candidate":
        return cls(candidate_id=d["candidate_id"], raw=d.get("raw", ""),
                   parsed_ok=bool(d.get("parsed_ok")), error=d.get("error", ""),
                   repaired=bool(d.get("repaired")),
                   dev_scores=list(d.get("dev_scores") or []),
                   fingerprint=d.get("fingerprint", ""))


class HarnessBundle:
    def __init__(self, spec_digest: str, carrier: str, candidates: List[Candidate],
                 selected_id: Optional[str], selection_examples_used: int,
                 synth_backend: Dict[str, Any], guard: str = "on",
                 created_at: Optional[str] = None, notes: List[str] = None,
                 selected_value: Any = None) -> None:
        self.spec_digest = spec_digest
        self.carrier = carrier
        self.candidates = candidates
        self.selected_id = selected_id
        self.selection_examples_used = selection_examples_used
        self.synth_backend = synth_backend
        self.guard = guard
        self.created_at = created_at or time.strftime("%Y-%m-%dT%H:%M:%S")
        self.notes = list(notes or [])
        # `selected_value` is the parsed harness (a dict for prompt-state, source
        # text for code-state). It is stored so a loaded bundle can run without
        # re-parsing, but it is derived from the selected candidate's `raw`.
        self.selected_value = selected_value

    # -- lookup -------------------------------------------------------------
    @property
    def selected(self) -> Optional[Candidate]:
        for c in self.candidates:
            if c.candidate_id == self.selected_id:
                return c
        return None

    def unusable(self) -> List[Candidate]:
        return [c for c in self.candidates if not c.parsed_ok]

    # -- serialization ------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "bundle_version": BUNDLE_VERSION,
            "created_at": self.created_at,
            "spec_digest": self.spec_digest,
            "carrier": self.carrier,
            "guard": self.guard,
            "selection_examples_used": self.selection_examples_used,
            "synth_backend": self.synth_backend,
            "selected_id": self.selected_id,
            "selected_value": self.selected_value,
            "notes": self.notes,
            "candidates": [c.to_dict() for c in self.candidates],
        }

    def save(self, path: "str | Path") -> Path:
        """Write ``bundle.json`` plus one file per candidate.

        Candidate sources are written out separately as well as inside the JSON:
        a human reviewing a synthesized harness should be able to open the winner
        as a normal source file, not scroll a JSON blob.
        """
        p = Path(path)
        p.mkdir(parents=True, exist_ok=True)
        (p / "bundle.json").write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        cdir = p / "candidates"
        cdir.mkdir(exist_ok=True)
        ext = ".py" if self.carrier == "code-state" else ".txt"
        for c in self.candidates:
            (cdir / ("%s%s" % (c.candidate_id, ext))).write_text(c.raw, encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: "str | Path") -> "HarnessBundle":
        p = Path(path)
        if p.is_dir():
            p = p / "bundle.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        return cls(
            spec_digest=d["spec_digest"], carrier=d["carrier"],
            candidates=[Candidate.from_dict(x) for x in d.get("candidates", [])],
            selected_id=d.get("selected_id"),
            selection_examples_used=int(d.get("selection_examples_used") or 0),
            synth_backend=dict(d.get("synth_backend") or {}),
            guard=d.get("guard", "on"), created_at=d.get("created_at"),
            notes=list(d.get("notes") or []), selected_value=d.get("selected_value"),
        )
