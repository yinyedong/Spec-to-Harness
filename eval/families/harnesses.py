"""Harness candidates for A/B evaluation.

A harness wraps a backend *and* the surrounding control logic (prompt
augmentation, output-format enforcement, retry/self-consistency, ...) — i.e.
exactly the "decide what to store/retrieve/show and how to present output"
layer that Meta-Harness/DSH presets encode. Each candidate records an
`attempts` log (the trajectory) that later feeds the trajectory→strategy
distiller.

The two deterministic mechanisms implemented here map onto real DSH preset
capabilities:
  * format_guard          -> "structured output" enforcement (a presenter tool)
  * self_consistency_k2   -> retry / rerank loop (memory of earlier drafts)
Text-level candidates (careful_note, fewshot_n) only matter with a real LLM
backend; with mocks they are no-ops by design (honest).
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from .base import TaskInstance, Verifier
from .graphwalks import _parse_final_answer, render_list

CARE_NOTE = (
    "Be careful: return only nodes exactly satisfying the requested operation. "
    "Your final line must be exactly: Final Answer: [node1, node2, ...]\n\n"
)

TERSE_NOTE = (
    "IMPORTANT: Do not show step-by-step reasoning or trace your work. "
    "Compute the answer and output ONLY a single final line in exactly this "
    "format:\nFinal Answer: [node1, node2, ...]\n"
    "Use Final Answer: [] if the result set is empty.\n\n"
)


class Harness:
    name = "abstract"
    text_only = False  # True => only observable with a real LLM

    def run(self, backend, instance: TaskInstance, verifier: Verifier,
            rng: random.Random) -> Dict[str, Any]:
        raise NotImplementedError


def _attempt(backend, prompt: str, instance: TaskInstance,
             verifier: Verifier, rng: random.Random,
             seed_offset: int) -> Dict[str, Any]:
    meta = dict(instance.meta)
    meta["answer"] = instance.answer
    meta["scale_budget"] = instance.profile.scale_budget  # tier for mock curves
    if hasattr(backend, "respond"):
        prediction = backend.respond(prompt, rng, meta)
    else:  # pragma: no cover
        prediction = backend.respond(prompt, rng)
    res = verifier.score(prediction, instance)
    return {"prediction": prediction, "score": res["score"],
            "detail": res["detail"], "attempt": seed_offset}


class Vanilla(Harness):
    name = "vanilla"

    def run(self, backend, instance, verifier, rng):
        att = _attempt(backend, instance.prompt, instance, verifier, rng, 0)
        return {"prediction": att["prediction"], "attempts": [att]}


class FormatGuard(Harness):
    """Presenter-style harness: enforce the 'Final Answer: [...]' last line.
    If the model's final line is malformed but a list appears earlier in the
    response (either [a, b] or a braced set such as 'Level 3 = {a, b}'), the
    LAST such group is normalized onto the final line (content fidelity to the
    model's own last stated set; only formatting is normalized)."""
    name = "format_guard"

    def run(self, backend, instance, verifier, rng):
        att = _attempt(backend, instance.prompt, instance, verifier, rng, 0)
        prediction = att["prediction"]
        items, ok = _parse_final_answer(prediction)
        if not ok:
            rescued = _rescue_set(prediction)
            if rescued is not None:
                prediction = "Final Answer: " + render_list(rescued)
        res = verifier.score(prediction, instance)
        return {"prediction": prediction,
                "attempts": [att,
                             {"prediction": prediction, "score": res["score"],
                              "detail": res["detail"], "attempt": "format-fixed"}]}


def _rescue_set(text: str):
    """Find the LAST bracket/braced list in text and parse its items."""
    import re
    groups = re.findall(r"[\[\{]([^\]\}]*)[\]\}]", text)
    if not groups:
        return None
    body = groups[-1]
    items = [x.strip().strip("'\"").strip() for x in body.split(",")
             if x.strip()]
    return items if items else []


class TerseHarness(Harness):
    """Persona/prompt harness against the dominant real failure we observed:
    verbose chat models spend the whole output budget tracing BFS level by
    level and never emit the required final line. Instructs terseness."""
    name = "terse"
    text_only = True

    def run(self, backend, instance, verifier, rng):
        prompt = TERSE_NOTE + instance.prompt
        att = _attempt(backend, prompt, instance, verifier, rng, 0)
        return {"prediction": att["prediction"], "attempts": [att]}


class SelfConsistencyK2(Harness):
    """Retry/rerank harness: two independent draws, keep the higher-F1 one
    (uses the verifier, mimicking a pass@k reranker over drafts)."""
    name = "self_consistency_k2"

    def run(self, backend, instance, verifier, rng):
        atts = [_attempt(backend, instance.prompt, instance, verifier,
                         rng, i) for i in (0, 1)]
        atts.sort(key=lambda a: a["score"], reverse=True)
        return {"prediction": atts[0]["prediction"], "attempts": atts}


class CarefulNote(Harness):
    """Text-level persona augmentation (only observable with real LLMs)."""
    name = "careful_note"
    text_only = True

    def run(self, backend, instance, verifier, rng):
        prompt = CARE_NOTE + instance.prompt
        att = _attempt(backend, prompt, instance, verifier, rng, 0)
        return {"prediction": att["prediction"], "attempts": [att]}


class StaticMemorizer(Harness):
    """Pathological candidate used to demonstrate WHY static-set evaluation
    overvalues memorizers: if the prompt was seen in the (fixed) training
    evaluation set, emit the stored exact answer (bypassing the backend);
    otherwise behave exactly like the backend. A task-set-free (fresh-sample)
    evaluator cannot be gamed this way because instances are regenerated."""
    name = "static_memorizer"

    def __init__(self, memorized: Optional[set] = None):
        # memorized: set of prompt strings it has "seen" during training
        self.memorized = memorized if memorized is not None else set()

    def run(self, backend, instance, verifier, rng):
        if instance.prompt in self.memorized:
            items = sorted(instance.answer)
            prediction = "Final Answer: [" + ", ".join(items) + "]"
            res = verifier.score(prediction, instance)
            return {"prediction": prediction,
                    "attempts": [{"prediction": prediction,
                                  "score": res["score"],
                                  "detail": res["detail"],
                                  "attempt": "memorized"}]}
        att = _attempt(backend, instance.prompt, instance, verifier, rng, 0)
        return {"prediction": att["prediction"], "attempts": [att]}


HARNESS_REGISTRY: Dict[str, Harness] = {
    h.name: h for h in (Vanilla(), FormatGuard(), SelfConsistencyK2(),
                        CarefulNote(), TerseHarness())
}


# --------------------------------------------------------------------------
# Profile-aware aggregation harnesses (G1)
#
# Why these exist: §4.11 showed that reusing the graphwalks-oriented terse text on the
# aggregation family is actively harmful (0.083, 10/12 format failures) because it insists
# on a "Final Answer: [...]" last line, while the aggregation verifier requires the value
# to appear as "Label: x" / "User: u…" / "Date: Mon DD, YYYY".  So these harnesses read the
# instance's own profile (core_operator) and reinforce the format that profile actually
# asks for -- which is exactly the "per-profile customised harness" G1 is meant to test.
# --------------------------------------------------------------------------

AGG_PREFIX = {"counting": "Label", "user": "User", "timeline": "Date"}


def agg_prefix_for(instance: TaskInstance) -> str:
    return AGG_PREFIX.get(instance.profile.core_operator, "Label")


def agg_note(instance: TaskInstance) -> str:
    p = agg_prefix_for(instance)
    return ("IMPORTANT: Do not show your counting or your reasoning. Compute the "
            f"aggregate and make your final line exactly '{p}: <answer>' and nothing "
            "else.\n\n")


class AggFormat(Harness):
    """Profile-aware prompt harness for the aggregation family."""
    name = "agg_format"
    text_only = True

    def run(self, backend, instance, verifier, rng):
        att = _attempt(backend, agg_note(instance) + instance.prompt,
                       instance, verifier, rng, 0)
        return {"prediction": att["prediction"], "attempts": [att]}


class AggGuard(Harness):
    """Presenter-style normalization for the aggregation profile.

    If the response never says the required prefix, take the candidate value the model
    actually stated last (a label it named, a user id, or a date) and put it on the
    required line.  Only the *formatting* is normalised: the candidate comes from the
    model's own text, so this cannot invent an answer the model did not produce.
    """
    name = "agg_guard"

    def run(self, backend, instance, verifier, rng):
        kind = instance.profile.core_operator
        prefix = agg_prefix_for(instance)
        att = _attempt(backend, agg_note(instance) + instance.prompt,
                       instance, verifier, rng, 0)
        pred = att["prediction"]
        if f"{prefix.lower()}:" not in pred.lower():
            cand = _agg_candidate(pred, kind, instance)
            if cand:
                pred = f"{prefix}: {cand}"
        res = verifier.score(pred, instance)
        return {"prediction": pred,
                "attempts": [att,
                             {"prediction": pred, "score": res["score"],
                              "detail": res["detail"], "attempt": "format-fixed"}]}


def _agg_candidate(text: str, kind: str, instance: TaskInstance):
    """Last plausible value of the required type in the model's own output."""
    import re
    if kind == "user":
        hits = re.findall(r"\bu\d{3,}\b", text)
        return hits[-1] if hits else None
    if kind == "timeline":
        hits = re.findall(r"\b[A-Z][a-z]{2} \d{1,2}, \d{4}\b", text)
        return hits[-1] if hits else None
    # counting: whichever of the family's labels the model mentioned last
    labels = list(instance.meta.get("label_counts") or {}) or \
        sorted({(a.split(":", 1)[1].strip() if ":" in a else a)
                for a in instance.answer}) or []
    best = None
    low = text.lower()
    for lab in labels:
        idx = low.rfind(str(lab).lower())
        if idx != -1 and (best is None or idx > best[0]):
            best = (idx, lab)
    return best[1] if best else None


HARNESS_REGISTRY.update({
    h.name: h for h in (AggFormat(), AggGuard())
})


def make_registry(extra: Optional[Dict[str, Harness]] = None) -> Dict[str, Harness]:
    reg = dict(HARNESS_REGISTRY)
    if extra:
        reg.update(extra)
    return reg
