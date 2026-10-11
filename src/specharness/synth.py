"""Synthesis and selection.

The procedure, in full:

1. Build one prompt: the carrier's meta-instruction + the task specification.
2. Sample it ``n`` times (default 12). These are **byte-identical requests**, so
   this is best-of-N sampling, not search -- any diversity comes from server-side
   nondeterminism, not from a loop that reacts to failures. ``temperature`` is 0
   where the provider allows it.
3. Parse each response; a response that fails to parse gets exactly one repair
   turn (the prototype allowed one).
4. Score the parseable candidates on the user's answered examples and take the
   argmax. **This is the only place answers are read**, and it is why at least
   one answered example is mandatory.

What this deliberately does NOT do: search, mutate candidates, keep a critic, or
feed failures back into the prompt. The paper measures the difference between
"more samples" (+0.091) and "better instructions" (+0.447) and finds the latter
about five times larger, so the budget goes to a fixed instruction, not to a loop.
"""

from __future__ import annotations

import concurrent.futures as _futures
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import prompts
from .backends import Backend
from .bundle import Candidate, HarnessBundle
from .carriers import Carrier, get_carrier
from .spec import HarnessSpec, WorkedExample

__all__ = ["SynthesisError", "synthesize", "select", "DEFAULT_N"]

DEFAULT_N = 12
REPAIRS = 1
MAX_PARALLEL = 6


class SynthesisError(RuntimeError):
    pass


def _synthesize_one(carrier: Carrier, spec: HarnessSpec, backend: Backend, index: int,
                    principles: bool, lang: str) -> Candidate:
    """One candidate: sample, parse, and (if needed) repair exactly once."""
    cid = "c%02d" % index
    prompt = carrier.synthesizer_prompt(spec, principles=principles, lang=lang)
    raw = backend.complete(prompt)
    res = carrier.parse(raw)
    repaired = False
    if not res.ok:
        rep = prompts.repair("prompt-state" if carrier.skill == "prompt-state" else "code-state",
                             lang=lang)
        # The repair prompt's placeholders are named in the template file.
        rep = rep.replace("{err}", res.error[:400]).replace("{code}", (raw or "")[:1500])
        raw2 = backend.complete(rep)
        res2 = carrier.parse(raw2)
        repaired = True
        if res2.ok:
            raw, res = raw2, res2
    return Candidate(
        candidate_id=cid, raw=raw, parsed_ok=res.ok,
        error="" if res.ok else res.error, repaired=repaired,
        fingerprint=carrier.fingerprint(res.value) if res.ok else "",
    )


def _score(carrier: Carrier, value: Any, examples: Sequence[WorkedExample],
           backend: Backend, judge: Optional[Callable[[str, str], float]]) -> List[float]:
    """Score one candidate on the answered examples.

    ``judge(prediction, expected) -> float in [0,1]`` decides what "right" means.
    It is required: this library cannot guess whether your answers are sets,
    labels or prose. The evaluation kit in ``eval/`` supplies the paper's two
    judges (set-F1 for graph families, exact match for aggregation).
    """
    if judge is None:
        raise SynthesisError(
            "selection needs a judge(prediction, expected) -> float in [0,1]. "
            "This library cannot guess how your answers should be compared; the "
            "eval kit provides set-F1 and exact-match judges."
        )
    scores: List[float] = []
    for ex in examples:
        try:
            pred, _calls = carrier.execute(value, ex.input, backend)
        except Exception:
            scores.append(0.0)
            continue
        try:
            scores.append(max(0.0, min(1.0, float(judge(pred, ex.answer)))))
        except Exception:
            scores.append(0.0)
    return scores


def synthesize(spec: HarnessSpec, backend: Backend, carrier: "Carrier | str" = "prompt-state",
               n: int = DEFAULT_N, judge: Optional[Callable[[str, str], float]] = None,
               principles: bool = True, lang: str = "en", parallel: int = MAX_PARALLEL,
               progress: Optional[Callable[[str], None]] = None
               ) -> HarnessBundle:
    """Synthesize ``n`` candidates, score them, and return the bundle."""
    car = get_carrier(carrier) if isinstance(carrier, str) else carrier
    say = progress or (lambda _m: None)

    say("synthesizing %d candidates from one prompt (temperature=0); "
        "this is best-of-N sampling, not search" % n)
    cands: List[Optional[Candidate]] = [None] * n
    with _futures.ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        futs = {pool.submit(_synthesize_one, car, spec, backend, i + 1, principles, lang): i
                for i in range(n)}
        for fut in _futures.as_completed(futs):
            i = futs[fut]
            try:
                cands[i] = fut.result()
            except Exception as exc:  # a backend hiccup must not lose the run
                cands[i] = Candidate(candidate_id="c%02d" % (i + 1), raw="",
                                     parsed_ok=False, error="backend: %s" % exc)
    candidates = [c for c in cands if c is not None]
    good = [c for c in candidates if c.parsed_ok]
    say("parsed ok: %d/%d%s" % (len(good), n,
        "" if len(good) == n else "  (parse failures: %s)"
        % ", ".join(c.candidate_id for c in candidates if not c.parsed_ok)))

    if not good:
        raise SynthesisError(
            "no candidate parsed. Errors:\n" + "\n".join(
                "  %s: %s" % (c.candidate_id, c.error[:160]) for c in candidates)
        )

    # Score every parseable candidate so the bundle records the full picture,
    # not just the winner's number.
    for c in good:
        res = car.parse(c.raw)
        c.dev_scores = _score(car, res.value, spec.worked_examples, backend, judge)

    selected, tied = select(good)
    best = selected.dev_score or 0.0
    # How many candidates the examples could not separate. This number is the
    # honest measure of how much the selection is worth: if 9 of 12 candidates
    # all score 1.0, the pick among them is arbitrary in candidate order, and any
    # error that only shows up outside the examples is a coin flip.
    tied_n = sum(1 for c in good if c.dev_score == best)
    say("selected %s  dev=%.4f  (selection used %d answered example(s))"
        % (selected.candidate_id, best, len(spec.worked_examples)))
    if tied:
        say("  TIE: %d of %d usable candidates scored %.4f. The answers do not "
            "separate them, so this pick is arbitrary in candidate order."
            % (tied_n, len(good), best))
        say("  Add an example that discriminates -- a boundary case, or one that "
            "exercises a rule your examples never exercise (a tie in a sort, a "
            "category that must be excluded, a format variant).")

    notes = []
    if tied:
        notes.append(
            "selection was tied: %d of %d usable candidates scored %.4f, so the pick "
            "was arbitrary in candidate order. The examples do not discriminate among "
            "them, which means any rule the examples never exercise is unverified for "
            "the candidate that was chosen. Add a discriminating example before "
            "trusting this harness." % (tied_n, len(good), best))
    if any(c.repaired for c in candidates):
        notes.append("repaired candidates: %s"
                     % ", ".join(c.candidate_id for c in candidates if c.repaired))

    return HarnessBundle(
        spec_digest=spec.digest(), carrier=car.skill, candidates=candidates,
        selected_id=selected.candidate_id,
        selection_examples_used=len(spec.worked_examples),
        synth_backend={"backend": backend.name, "model": getattr(backend, "model", None),
                       "temperature": getattr(backend, "temperature", None), "n": n},
        guard="on", notes=notes,
        selected_value=car.parse(selected.raw).value,
    )


def select(candidates: Sequence[Candidate]) -> Tuple[Candidate, bool]:
    """Argmax over dev scores, stable in candidate order. Returns (pick, tied)."""
    scored = [c for c in candidates if c.dev_score is not None]
    if not scored:
        return candidates[0], True
    best = max(c.dev_score for c in scored)
    winners = [c for c in scored if c.dev_score == best]
    return winners[0], len(winners) > 1
