"""Learn to select an inheriting consumer and choose a repair from its contract."""

from __future__ import annotations

from itertools import batched

from . import profile_learning as profile
from . import revision_learning as paired
from .consumer_env import BUDGET, LEVELS, MEMBERS, ConsumerEnv, layout_signature

FORMAT = "patchwork-consumer-policy-v1"
DEFAULT_LAYOUTS = paired.DEFAULT_LAYOUTS
SEEDS = paired.SEEDS
MODES = (
    "trained",
    "untrained",
    "masked_contract",
    "masked_relationship",
    "always_shared",
    "always_local",
    "reference",
)
ROWS = (*profile.ROWS, "consumer", "owner:unknown")


class Investigator(profile.Investigator):
    def __init__(self, table, mode, rng=None, episodes=0):
        super().__init__(table, mode, rng, episodes)
        self.source = None

    def select(self, record):
        if record["kind"] != "source":
            return super().select(record)
        self.source = record
        features = [
            int(
                self.mode != "masked_relationship" and link["effective_rule"] == record["component"]
            )
            for link in record["links"]
        ]
        return self.rank("consumer", features)

    def describe(self, record, component):
        evidence = super().describe(record, component)
        if record["kind"] == "source":
            link = next(link for link in record["links"] if link["component"] == component)
            evidence.update(rule_record=record["component"], effective_rule=link["effective_rule"])
        return evidence

    def patch(self, report, binding, consumer):
        if self.mode == "always_shared":
            owner = 0
        elif self.mode == "always_local":
            owner = 1
        elif self.mode == "masked_contract":
            owner = self.choose("owner:unknown", None)
        else:
            different = consumer["expected"] != report["expected"]
            owner = self.choose("owner:" + ("different" if different else "same"), int(different))
        return paired.SCOPES[owner], self.select_edit()

    def select_edit(self):
        operation = self.source["operation"]
        edit = self.choose("edit:" + operation, int(operation == "max"))
        return paired.EDITS[edit]

    def diagnostics(self, grade):
        return {
            **super().diagnostics(grade),
            "consumer_correct": grade["consumer_first_correct"],
            "consumers_checked": grade["siblings"],
            "consumers_passed": grade["siblings_passed"],
        }


def run(seed, member, table, *, mode="trained", rng=None, episodes=0, trace=False):
    paired.check_mode(seed, mode, rng, MODES)
    return paired.rollout(
        ConsumerEnv(), Investigator(table, mode, rng, episodes), seed, member, trace
    )


def config(policy_seed, layouts):
    return paired.config(policy_seed, layouts, budget=BUDGET)


def fit(*, policy_seed=17, layouts=DEFAULT_LAYOUTS, episodes=None):
    return paired.train_pairs(run, FORMAT, ROWS, config(policy_seed, layouts), episodes)


def validate(model):
    paired.validate_pairs(
        model,
        FORMAT,
        config,
        ROWS,
        {"link": 5, "handler": 1, "rule": 1, "consumer": 1, "owner": 1, "edit": 1},
    )


def summarize(results):
    score = profile.summarize(results, len(LEVELS))
    for key in ("consumer_correct", "consumers_checked", "consumers_passed"):
        score[key] = sum(result[key] for result in results)
    score["paired_scope_divergences"] = sum(
        a["scope"] != b["scope"] for a, b in batched(results, 2)
    )
    return score


def evaluate(model, *, include_cases=False, split="test"):
    validate(model)
    return paired.score_pairs(
        model, split, include_cases, MODES, ROWS, run, summarize, layout_signature
    )


def replay(model, seed):
    validate(model)
    members = [run(seed, m, model["policy"], trace=True) for m in MEMBERS]
    return dict(
        schema="patchwork-consumer-replay-v1",
        seed=seed,
        members=members,
        divergence=paired.divergences(members),
    )
