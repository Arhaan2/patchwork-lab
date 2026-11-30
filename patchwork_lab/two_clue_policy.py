"""Learn what a second batch report adds to the frozen export-retention locator."""

from __future__ import annotations

import hashlib
import random
from fractions import Fraction

from . import membership_policy
from .consumer_env import BUDGET, MEMBERS
from .group_choice_env import GroupChoiceEnv
from .group_choice_study import export_weights
from .localization_env import GROUP_BUDGET
from .scale_study import digest

TWO_CLUE_VERSION = "patchwork-two-clue-1"
TRAIN = range(17000, 17512)
_OTHER = {"revision": "schedule", "schedule": "revision"}
_LABELS = {
    "revision": "A second batch report cites a recent export revision.",
    "schedule": "A second batch report cites a change in the export schedule.",
    "none": "No second batch report is available.",
}


class TwoClueEnv(GroupChoiceEnv):
    """Expose one extra optional report on the original simulated batch."""

    def __init__(self, *, budget=BUDGET, group_budget=GROUP_BUDGET, mask_secondary=False):
        super().__init__(budget=budget, group_budget=group_budget)
        self.mask_secondary = mask_secondary

    def reset(self, seed, member=MEMBERS[0]):
        opening, info = super().reset(seed, member)
        signal = "none"
        if not self.mask_secondary and self._signal in _OTHER:
            other = _OTHER[self._signal]
            # The simulator models report reliability from its synthetic retention fixture.
            # The learner only sees emitted reports and the results of public group checks.
            hit = any(
                export.component in self._cohorts[other] and export.fails(self._batch.request)
                for export in self._batch.exports
            )
            rng = random.Random(hashlib.sha256(f"{TWO_CLUE_VERSION}/{seed}".encode()).digest())
            if rng.randrange(10) < (8 if hit else 1):
                signal = other
        opening["data"]["secondary_clue"] = {"signal": signal, "label": _LABELS[signal]}
        return opening, info


def _cell(in_first, in_second):
    return f"{int(in_first)}{int(in_second)}"


def fit_secondary(seeds=TRAIN, env_type=TwoClueEnv):
    """Count reports given the membership of an export found through ordinary halving."""
    seeds = tuple(seeds)
    if not seeds or len(set(seeds)) != len(seeds) or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct, designated calibration layouts for the second report.")
    groups = {
        signal: {cell: {"batches": 0, "flagged": 0} for cell in ("00", "01", "10", "11")}
        for signal in _OTHER
    }
    neutral = 0
    for seed in seeds:
        env = env_type()
        opening, _ = env.reset(seed, member=MEMBERS[0])
        batch = opening["data"]
        candidates = batch["candidates"]
        while len(candidates) > 1:
            result, _, done, truncated, _ = env.step({"type": "check_group", "group": "half"})
            if done or truncated or result["event"] != "group_check":
                raise ValueError("A calibration group check failed.")
            candidates = result["data"]["candidates"]
        component = candidates[0]
        selected = env.step({"type": "select_export", "component": component})[0]
        if selected["event"] != "report":
            raise ValueError("A calibration selection failed to identify the export.")
        first = batch["clue"]["signal"]
        if first == "none":
            neutral += 1
            continue
        cell = _cell(
            component in batch["cohorts"][first], component in batch["cohorts"][_OTHER[first]]
        )
        counts = groups[first][cell]
        counts["batches"] += 1
        counts["flagged"] += batch["secondary_clue"]["signal"] == _OTHER[first]
    return dict(
        format="patchwork-two-clue-likelihood-v1",
        training=dict(
            layouts=len(seeds),
            seed_range=[min(seeds), max(seeds)],
            seed_manifest_sha256=digest(list(seeds)),
        ),
        groups=groups,
        neutral_batches=neutral,
        prior_flagged=1,
        prior_unflagged=1,
    )


def _likelihoods(batch, secondary):
    first = batch["clue"]["signal"]
    flag = batch.get("secondary_clue", {}).get("signal", "none")
    if secondary is None or flag == "none":
        return {}
    if _OTHER.get(first) != flag:
        raise ValueError("A second batch report must cite the other published cohort.")
    prior = secondary["prior_flagged"]
    return {
        cell: Fraction(
            row["flagged"] + prior, row["batches"] + prior + secondary["prior_unflagged"]
        )
        for cell, row in secondary["groups"][first].items()
    }


def weights(batch, primary, secondary=None):
    """Weight every export by its exact prior times the conditional report likelihood."""
    original = export_weights(batch, primary)
    likelihoods = _likelihoods(batch, secondary)
    if not likelihoods:
        return original
    first = batch["clue"]["signal"]
    first_cohort, second_cohort = (set(batch["cohorts"][key]) for key in (first, _OTHER[first]))
    return {
        key: weight * likelihoods[_cell(key in first_cohort, key in second_cohort)]
        for key, weight in original.items()
    }


def ordered_exports(batch, primary, secondary=None):
    """Use the same stable slot assignment as the frozen one-clue locator."""
    return membership_policy.assign_slots(batch["exports"], weights(batch, primary, secondary))


def export_evidence(batch, export_id, primary, secondary=None):
    """Public inputs and exact weights for one replayed assignment."""
    first = batch["clue"]["signal"]
    inside_first = export_id in batch["cohorts"].get(first, ())
    inside_second = export_id in batch["cohorts"].get(_OTHER.get(first), ())
    weight = export_weights(batch, primary)[export_id]
    likelihood = _likelihoods(batch, secondary).get(_cell(inside_first, inside_second))
    combined = weight * likelihood if likelihood is not None else weight
    return dict(
        primary_member=inside_first,
        secondary_member=inside_second,
        primary_weight=[weight, 1],
        secondary_likelihood=[likelihood.numerator, likelihood.denominator]
        if likelihood is not None
        else None,
        combined_weight=[combined.numerator, combined.denominator],
    )


def locate(env, opening, primary, secondary=None):
    order = ordered_exports(opening["data"], primary, secondary)
    return membership_policy.locate(env, opening, primary, order=order)
