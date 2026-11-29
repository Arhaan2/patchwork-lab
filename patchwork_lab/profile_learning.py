"""Learn to resolve an export's retention definition in the selected handler."""

from __future__ import annotations

from . import registry_learning as registry
from . import revision_learning as paired
from .profile_env import BUDGET, LEVELS, MEMBERS, ProfileEnv, layout_signature

DEFAULT_LAYOUTS = paired.DEFAULT_LAYOUTS
SEEDS = paired.SEEDS
LEVEL_COUNT = len(LEVELS)
FORMAT = "patchwork-profile-policy-v1"
MODES = ("trained", "untrained", "masked_profile", "masked_fields", "always_default", "reference")
ROWS = (*registry.ROWS, "rule:present", "rule:absent", "rule:unknown")
# A cold policy and an unknown context break ties toward the handler default.
CHOICES = ("default", "profile")


class Investigator(registry.Investigator):
    def __init__(self, table, mode, rng=None, episodes=0):
        super().__init__(table, mode, rng, episodes)
        self.manifest = self.profile = self.matched = self.rule = None

    def select(self, record):
        if record["kind"] == "manifest":
            self.manifest = record["component"]
            self.profile = None if self.mode == "masked_profile" else record["export_profile"]
        if record["kind"] != "handler":
            return super().select(record)
        if self.profile is None or self.mode == "masked_fields":
            context = "unknown"
        else:
            self.matched = any(
                row["profile"] == self.profile and row["field"] == "retention"
                for row in record["profile_fields"]
            )
            context = "present" if self.matched else "absent"
        choice = (
            0 if self.mode == "always_default" else self.choose("rule:" + context, self.matched)
        )
        self.rule = CHOICES[choice]
        key = self.profile if self.rule == "profile" else "default"
        # Even an arbitrary checkpoint can request a profile with its memory masked.
        if key is None:
            key = next(link["key"] for link in record["links"] if link["key"] != "default")
        return next(i for i, link in enumerate(record["links"]) if link["key"] == key)

    def describe(self, record, component):
        evidence = super().describe(record, component)
        if record["kind"] == "handler":
            evidence.update(
                manifest=self.manifest,
                export_profile=self.profile,
                handler_record=record["component"],
                matched=self.matched,
                rule=self.rule,
            )
        return evidence

    def diagnostics(self, grade):
        return {
            "handler": self.handler,
            "active_handler": grade["active_handler"],
            "handler_correct": grade["handler_first_correct"],
            "rule": self.rule,
            "active_rule": grade["active_rule"],
            "rule_correct": grade["rule_first_correct"],
        }


def run(seed, member, table, *, mode="trained", rng=None, episodes=0, trace=False):
    paired.check_mode(seed, mode, rng, MODES)
    return paired.rollout(
        ProfileEnv(), Investigator(table, mode, rng, episodes), seed, member, trace
    )


def config(policy_seed, layouts):
    return paired.config(policy_seed, layouts, budget=BUDGET)


def fit(*, policy_seed=17, layouts=DEFAULT_LAYOUTS, episodes=None):
    return paired.train_pairs(run, FORMAT, ROWS, config(policy_seed, layouts), episodes)


def validate(model):
    paired.validate_pairs(
        model, FORMAT, config, ROWS, {"link": 5, "handler": 1, "rule": 1, "owner": 1, "edit": 1}
    )


def summarize(results, levels=LEVEL_COUNT):
    score = registry.summarize(results, levels)
    score["rule_correct"] = sum(r["rule_correct"] for r in results)
    score["per_rule"] = {}
    for rule in CHOICES:
        selected = [r for r in results if r["active_rule"] == rule]
        score["per_rule"][rule] = {
            "episodes": len(selected),
            "rule_correct": sum(r["rule_correct"] for r in selected),
            "full_repairs": sum(r["success"] for r in selected),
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
    return dict(
        schema="patchwork-profile-replay-v1",
        seed=seed,
        members=members,
        divergence=paired.divergences(members),
    )
