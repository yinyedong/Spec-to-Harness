"""OOLONG-style aggregation task family (offline, constructed-label verifier).

Mirrors the official OOLONG-synth semantics (verified against the HF card and
sample rows, see refs/): a context lists N atomic items (text messages) that
each carry a Date, a User, and a known Label; questions ask for deterministic
aggregates over those labels (counting / user / timeline families). The model
may be given labels in-context (with_labels=True) or must classify each line
itself before aggregating (with_labels=False, the harder variant).

Verifier type = CONSTRUCTED_LABEL: content is deterministic templates; answers
are computed at construction time, so any new instance is scorable exactly.

Items are generated WITHOUT an LLM here (templated text per topic with
watermark-free wording); the semantics — atomic items + known labels +
deterministic aggregation + context/question split — are what we validate, and
an LLM content bank can be dropped in later without touching the verifier.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .base import CONSTRUCTED_LABEL, TaskInstance, TaskProfile, Verifier

# label taxonomy for the "spam/ham-like" topic used by default
DEFAULT_LABELS = ["spam", "ham"]

# deterministic text pools per label (avoid trivial memorization patterns)
_POOL_SPAM = [
    "URGENT your prize of 900 pounds is waiting; call now to claim.",
    "You have been selected for a free gift voucher; reply MUSIC to enter.",
    "Congratulations! Your number was drawn for a cash award today.",
    "Limited offer: claim your reward before midnight, text STOP to opt out.",
    "Your account has won a holiday; confirm your details immediately.",
]
_POOL_HAM = [
    "Are we still meeting for lunch tomorrow at the usual place?",
    "The report is ready; I left it on your desk this morning.",
    "Don't forget to pick up milk on the way home tonight.",
    "That was a great movie; let's watch the sequel next weekend.",
    "Happy birthday! Hope you have a wonderful day today.",
]
_POOLS = {"spam": _POOL_SPAM, "ham": _POOL_HAM}

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

TIER_ITEMS = {"short": 10, "medium": 60, "long": 400}

# question kinds across the three OOLONG families
KIND_COUNTING = "counting"      # aggregate over labels
KIND_USER = "user"              # aggregate over users (who has label L most)
KIND_TIMELINE = "timeline"      # date-frequency / before-after comparisons


def _render_date(rng: random.Random) -> str:
    return (f"{rng.choice(_MONTHS)} {rng.randint(1, 28)}, "
            f"{rng.randint(2022, 2025)}")


def _render_line(date: str, user: str, text: str,
                 label: Optional[str]) -> str:
    base = f"Date: {date} || User: {user} || Instance: {text}"
    return base + (f" || Label: {label}" if label is not None else "")


class OOLONGAggFamily:
    """Sample aggregation instances of any size with deterministic answers."""

    verifier_type = CONSTRUCTED_LABEL

    def __init__(self, labels: Optional[List[str]] = None,
                 rng: Optional[random.Random] = None,
                 tier_items: Optional[Dict[str, int]] = None,
                 with_labels_prob: float = 0.5,
                 n_users: int = 6):
        self.labels = labels or list(DEFAULT_LABELS)
        self._rng = rng or random.Random()
        self.tier_items = dict(tier_items or TIER_ITEMS)
        self.with_labels_prob = with_labels_prob
        self.n_users = n_users

    # -- instance construction ---------------------------------------------

    def sample(self, tier: str = "short", seed: Optional[int] = None,
               kind: Optional[str] = None,
               with_labels: Optional[bool] = None) -> TaskInstance:
        rng = random.Random(seed) if seed is not None else self._rng
        n = self.tier_items[tier]
        with_lbl = (rng.random() < self.with_labels_prob
                    if with_labels is None else with_labels)
        users = [f"u{1000 + i}" for i in range(self.n_users)]

        # build items with a deliberate label distribution (>=2 labels, no ties
        # for the target statistic where ties would be ambiguous)
        items, label_counts = self._make_items(rng, n, users)
        kind = kind or rng.choice([KIND_COUNTING, KIND_COUNTING,
                                   KIND_USER, KIND_TIMELINE])

        if kind == KIND_COUNTING:
            question, answer = self._q_counting(rng, label_counts)
        elif kind == KIND_USER:
            question, answer = self._q_user(rng, items, label_counts)
        else:
            question, answer = self._q_timeline(rng, items, label_counts)

        header = self._header(n, with_lbl)
        body = "\n".join(_render_line(d, u, t,
                                      l if with_lbl else None)
                         for d, u, t, l in items)
        context = header + "\n\n" + body + "\n\n"
        profile = TaskProfile(
            family="oolong-agg",
            core_operator=kind,
            verifier_type=self.verifier_type,
            scale_axis="num_items",
            scale_budget=tier,
            answer_form="label-or-value",
        )
        return TaskInstance(
            profile=profile,
            prompt=context + question,
            answer=[answer],
            prompt_chars=len(context) + len(question),
            meta={"num_items": n,
                  "with_labels": with_lbl,
                  "label_counts": dict(label_counts),
                  "seed": seed,
                  "kind": kind},
        )

    def _header(self, n: int, with_lbl: bool) -> str:
        lab = ", ".join(self.labels)
        prefix = ("The following lines contain %d text messages, one per "
                  "line. Each text message can be classified as %s.\n" % (n, lab))
        if with_lbl:
            note = "Each line already shows its label."
        else:
            note = "Each line does NOT show its label; classify it yourself."
        return (prefix + note + " You will be asked to answer questions about "
                "the aggregate label statistics across all %d examples in this "
                "dataset. Do not try to guess, estimate, or approximate the "
                "result. Calculate the exact answer given these datapoints." % n)

    def _make_items(self, rng, n: int, users):
        """Return (items[(date,user,text,label)], Counter) with no ambiguity for
        the most-common statistic and at least two labels present."""
        k = len(self.labels)
        # partition n among labels: ensure min(n//(k*2),1) each, remainder random
        counts = [1] * k
        for _ in range(n - k):
            counts[rng.randrange(k)] += 1
        # ensure a strict argmax exists for most_common questions
        while max(counts) == sorted(counts)[-2]:
            i = rng.randrange(k)
            if counts[i] == min(counts):
                counts[i] += 1
        items: List[Tuple[str, str, str, str]] = []
        users_pool = list(users)
        for li, lab in enumerate(self.labels):
            pool = _POOLS.get(lab) or _POOLS[self.labels[0]]
            for _ in range(counts[li]):
                date = _render_date(rng)
                user = rng.choice(users_pool)
                text = rng.choice(pool)
                items.append((date, user, text, lab))
        rng.shuffle(items)
        counts_d = {self.labels[i]: counts[i] for i in range(k)}
        return items, counts_d

    # -- question families -------------------------------------------------

    def _q_counting(self, rng, label_counts):
        k = self.labels
        most = max(k, key=lambda x: label_counts[x])
        if rng.random() < 0.5:
            return (f"In the above data, which of the labels is the most "
                    f"common? Give your final answer in the form 'Label: "
                    f"answer' where answer is one of the labels: "
                    f"{', '.join(k)}.", f"Label: {most}")
        least = min(k, key=lambda x: label_counts[x])
        return (f"In the above data, which of the labels is the least "
                f"common? Give your final answer in the form 'Label: "
                f"answer' where answer is one of the labels: "
                f"{', '.join(k)}.", f"Label: {least}")

    def _q_user(self, rng, items, label_counts):
        # pick label with a user having strictly the most instances
        lab = max(self.labels, key=lambda x: label_counts[x])
        by_user = {}
        for d, u, t, l in items:
            if l == lab:
                by_user[u] = by_user.get(u, 0) + 1
        top = max(by_user, key=lambda u: by_user[u])
        return (f"In the above data, which user has the most instances with "
                f"the label {lab}? Give your final answer in the form 'User: "
                f"[X]' where [X] is the user ID.", f"User: {top}")

    def _q_timeline(self, rng, items, label_counts):
        # date with the most messages
        by_date = {}
        for d, u, t, l in items:
            by_date[d] = by_date.get(d, 0) + 1
        top = max(by_date, key=lambda d: by_date[d])
        return (f"In the above data, which date is represented most often? "
                f"Give your final answer in the form 'Date: [X]' where [X] "
                f"is the date in the format Mon DD, YYYY.", f"Date: {top}")


# --------------------------------------------------------------------------
# Verifier: exact normalized match on the required answer format
# --------------------------------------------------------------------------

class OOLONGAggVerifier(Verifier):
    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        det = self._extract(prediction)
        got = self._norm(det["value"])
        target = self._norm(instance.answer[0])
        match = got == target and det["ok"]
        return {"score": 1.0 if match else 0.0,
                "detail": {"extracted": det["value"], "target": instance.answer[0],
                           "ok": det["ok"], "match": match}}

    @staticmethod
    def _norm(value: str) -> str:
        v = value.strip().lower().rstrip(".,;")
        for prefix in ("label:", "user:", "date:"):
            if v.startswith(prefix):
                v = v[len(prefix):].strip()
                break
        return v

    @staticmethod
    def _extract(prediction: str) -> Dict[str, Any]:
        txt = prediction.strip()
        low = txt.lower()
        for prefix in ("label:", "user:", "date:"):
            idx = low.find(prefix)
            if idx != -1:
                rest = txt[idx + len(prefix):].strip().rstrip(".,;")
                return {"value": prefix.capitalize() + " " + rest, "ok": True}
        # fall back to whole last non-empty line
        lines = [l for l in txt.splitlines() if l.strip()]
        if lines:
            return {"value": lines[-1].strip(), "ok": False}
        return {"value": "", "ok": False}
