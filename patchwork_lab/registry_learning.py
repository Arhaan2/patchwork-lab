"""Learn to resolve a handler using an earlier export schema and a registry range."""

from __future__ import annotations

from . import revision_learning as paired
from .registry_env import BUDGET, LEVELS, MEMBERS, RegistryEnv, layout_signature

DEFAULT_LAYOUTS = paired.DEFAULT_LAYOUTS
LEVEL_COUNT = len(LEVELS)
SEEDS = paired.SEEDS
FORMAT = "patchwork-registry-policy-v1"
MODES = ("trained", "untrained", "masked_schema", "masked_range", "always_preferred", "reference")
HANDLERS = ("preferred", "fallback")
ROWS = (*paired.ROWS, "handler:inside", "handler:outside", "handler:unknown")


class Investigator(paired.Investigator):
    """The schema is remembered only if this episode visited its configuration."""

    def __init__(self, table, mode, rng=None, episodes=0):
        super().__init__(table, mode, rng, episodes)
        self.schema = self.configuration = self.compatible = self.handler = None

    def select(self, record):
        if record["kind"] == "configuration":
            self.schema = None if self.mode == "masked_schema" else record["export_schema"]
            self.configuration = record["component"]
        if record["kind"] != "registry":
            return super().select(record)
        if self.schema is None or self.mode == "masked_range":
            context = "unknown"
        else:
            self.compatible = record["preferred_min"] <= self.schema <= record["preferred_max"]
            context = "inside" if self.compatible else "outside"
        if self.mode == "always_preferred":
            choice = 0
        elif self.mode == "reference":
            choice = int(not self.compatible)
        else:
            choice = self.choose("handler:" + context, None)
        self.handler = HANDLERS[choice]
        return next(i for i, link in enumerate(record["links"]) if link["key"] == self.handler)

    def describe(self, record, component):
        evidence = super().describe(record, component)
        if record["kind"] == "registry":
            evidence.update(
                configuration=self.configuration,
                export_schema=self.schema,
                registry=record["component"],
                preferred_min=record["preferred_min"],
                preferred_max=record["preferred_max"],
                compatible=self.compatible,
                handler=self.handler,
            )
        return evidence

    def diagnostics(self, grade):
        return {
            "handler": self.handler,
            "active_handler": grade["active_handler"],
            "handler_correct": grade["first_choice_correct"][-1],
        }


def run(seed, member, table, *, mode="trained", rng=None, episodes=0, trace=False):
    paired.check_mode(seed, mode, rng, MODES)
    return paired.rollout(
        RegistryEnv(), Investigator(table, mode, rng, episodes), seed, member, trace
    )


def config(policy_seed, layouts):
    return paired.config(policy_seed, layouts, budget=BUDGET)


def fit(*, policy_seed=17, layouts=DEFAULT_LAYOUTS, episodes=None):
    return paired.train_pairs(run, FORMAT, ROWS, config(policy_seed, layouts), episodes)


def validate(model):
    paired.validate_pairs(
        model, FORMAT, config, ROWS, {"link": 5, "handler": 1, "owner": 1, "edit": 1}
    )


def summarize(results, levels=LEVEL_COUNT):
    score = paired.summarize(results, levels)
    score["handler_correct"] = sum(r["handler_correct"] for r in results)
    score["per_handler"] = {}
    for handler in HANDLERS:
        rows = [r for r in results if r["active_handler"] == handler]
        score["per_handler"][handler] = {
            "episodes": len(rows),
            "handler_correct": sum(r["handler_correct"] for r in rows),
            "full_repairs": sum(r["success"] for r in rows),
        }
    return score


def evaluate(model, *, include_cases=False, split="test"):
    validate(model)
    return paired.score_pairs(
        model, split, include_cases, MODES, ROWS, run, summarize, layout_signature
    )


def replay(model, seed):
    validate(model)
    members = [run(seed, m, model["policy"], trace=True) for m in MEMBERS]
    return {
        "schema": "patchwork-registry-replay-v1",
        "seed": seed,
        "members": members,
        "divergence": paired.divergences(members),
    }
