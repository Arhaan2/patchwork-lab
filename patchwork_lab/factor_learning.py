"""Learn a conversion edit and, when needed, its integer operand from terminal rewards."""

from __future__ import annotations

import random

from . import membership_policy, telemetry_edit
from .budget_study import LOCATOR_DIGEST
from .consumer_env import MEMBERS
from .factor_env import FactorEnv
from .revision_learning import mean
from .scale_study import digest
from .transfer_study import CHECKPOINTS, run_repair

FORMAT = "patchwork-factor-edit-policy-v1"
TRAIN = range(23000, 23128)
POLICY_SEED = 17
MASK_SEED = 61
# Authenticated portable edit tables from the previous study.
DIRECTION_CHECKPOINTS = {
    "frozen": "adbf8c117de6634da28688cce16e7cd1828169eb75b8ea3f674f9012ea0f0ff9",
    "fresh": "862b7662f5ad7b521b70e1799eb3596f6426f6741d71d95277cf55c1e07d0d14",
}
# Tie breaks retain this declared order after JSON serialization.
STRATEGIES = ("direction", "installed", "witness_lower", "witness_upper", "descriptor")


def witness_estimates(operation, reading, expected):
    """Integer estimates using one positive reading, with floor rounding on division."""
    if reading <= 0 or expected < 0:
        raise ValueError("The conversion witness needs a positive input and nonnegative output.")
    if operation == "multiply":
        estimate = max(1, expected // reading)
        return estimate, estimate
    # floor(reading / factor) == expected implies these endpoints when expected > 0.
    # A zero output gives just a lower bound. Both estimates then use the first legal value.
    lower = reading // (expected + 1) + 1
    upper = max(1, reading // expected) if expected else lower
    return lower, upper


class FactorInvestigator(telemetry_edit.EditInvestigator):
    def __init__(self, model, direction_adapter, mixed_rows, *, exploration=None):
        super().__init__(model, direction_adapter["rows"])
        self.mixed_rows = mixed_rows
        self.exploration = exploration
        self.contract = None
        self.witness = None
        self.mixed_decision = None

    def select(self, record):
        if record["kind"] == "descriptor":
            self.contract = record.get("contract")
        return super().select(record)

    def patch(self, report, binding, consumer):
        if self.source.get("factor_edit") == "factor":
            self.witness = report["fixture"]["reading"], report["expected"]
        return super().patch(report, binding, consumer)

    def select_edit(self):
        direction = super().select_edit()
        if self.witness is None:
            return direction
        reading, expected = self.witness
        installed = self.source["factor"]
        contract_factor = self.contract["fine_per_coarse"] if self.contract else None
        lower, upper = witness_estimates(self.source["operation"], reading, expected)
        values = dict(installed=installed, witness_lower=lower, witness_upper=upper)
        if contract_factor is None:
            predicted = reading * installed if direction == "multiply" else reading // installed
            context = (
                "witness:direction_matches"
                if predicted == expected
                else "witness:direction_differs"
            )
        else:
            values["descriptor"] = contract_factor
            context = (
                "contract:scale_matches"
                if contract_factor == installed
                else "contract:scale_differs"
            )
        choices = [key for key in STRATEGIES if key == "direction" or key in values]
        if self.exploration is None:
            row = self.mixed_rows[context]
            if any(row[key][0] == 0 for key in choices):
                raise ValueError("This released context needs training on every legal strategy.")
            strategy = max(choices, key=lambda key: mean(row[key]))
        else:
            row = self.mixed_rows.setdefault(context, {key: [0, 0] for key in choices})
            least = min(row[key][0] for key in choices)
            strategy = self.exploration.choice([key for key in choices if row[key][0] == least])
        self.decisions.append((context, strategy))
        self.mixed_decision = dict(
            context=context,
            strategy=strategy,
            direction_candidate=direction,
            factor_candidates=values,
        )
        if strategy == "direction":
            return direction
        return {"edit": "factor", "factor": values[strategy]}


def _parents(model, direction_adapter):
    base, direction = digest(model), digest(direction_adapter)
    if direction_adapter["base_checkpoint_sha256"] != base or not any(
        base == checkpoint and direction == DIRECTION_CHECKPOINTS[agent]
        for agent, checkpoint in CHECKPOINTS.items()
    ):
        raise ValueError(
            "Use a released original agent with its matching frozen telemetry edit table."
        )
    return base, direction


def fit(model, direction_adapter, locator, seeds=TRAIN):
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct, ascending layouts from the mixed telemetry training split.")
    parents = _parents(model, direction_adapter)
    if digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Use the frozen one-clue locator.")
    exploration = random.Random(POLICY_SEED)
    masks = random.Random(MASK_SEED)
    rows = {}
    passed = 0
    for seed in seeds:
        masked_member = masks.choice(MEMBERS)
        for member in MEMBERS:
            env = FactorEnv(mask_contract=member == masked_member)
            opening, _ = env.reset(seed, member=member)
            search = membership_policy.locate(env, opening, locator)
            if not search["located"]:
                raise ValueError("The frozen locator did not identify the failed export.")
            investigator = FactorInvestigator(
                model, direction_adapter, rows, exploration=exploration
            )
            episode = run_repair(env, search["selection"]["observation"], investigator)
            if not episode["submitted"] or investigator.mixed_decision is None:
                raise ValueError("Training did not reach a native mixed telemetry submission.")
            context, strategy = investigator.decisions[-1]
            reward = episode["trace"][-1]["reward"]
            if reward not in (-1, 1):
                raise ValueError("Unexpected terminal conversion reward.")
            rows[context][strategy][0] += 1
            rows[context][strategy][1] += int(reward)
            passed += int(episode["success"])
    if _parents(model, direction_adapter) != parents or digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Mixed training modified a frozen input.")
    return dict(
        format=FORMAT,
        base_checkpoint_sha256=parents[0],
        direction_checkpoint_sha256=parents[1],
        locator_sha256=LOCATOR_DIGEST,
        strategies=list(STRATEGIES),
        rows=rows,
        training=dict(
            seed_range=[seeds[0], seeds[-1]],
            manifest_sha256=digest(list(seeds)),
            layouts=len(seeds),
            episodes=len(seeds) * len(MEMBERS),
            visible_episodes=len(seeds),
            masked_episodes=len(seeds),
            passed=passed,
            policy_seed=POLICY_SEED,
            mask_seed=MASK_SEED,
            exploration="Least-tried legal edit strategy per public context, seeded tie breaks.",
            masking="One randomly assigned member per training pair sees its unit contract masked.",
            operand_sources=(
                "Installed factor, integer witness estimates, or the visible descriptor."
            ),
            reward="Native terminal submission reward (+1 or -1).",
        ),
    )


def repair(env, initial, model, direction_adapter, mixed_adapter):
    base, direction = _parents(model, direction_adapter)
    if (
        mixed_adapter["format"] != FORMAT
        or mixed_adapter["strategies"] != list(STRATEGIES)
        or mixed_adapter["base_checkpoint_sha256"] != base
        or mixed_adapter["direction_checkpoint_sha256"] != direction
        or mixed_adapter["locator_sha256"] != LOCATOR_DIGEST
    ):
        raise ValueError("The mixed edit table belongs to different frozen inputs.")
    investigator = FactorInvestigator(model, direction_adapter, mixed_adapter["rows"])
    episode = run_repair(env, initial, investigator)
    if investigator.mixed_decision is not None:
        episode["mixed_decision"] = investigator.mixed_decision
        episode["factor"] = episode["trace"][-1]["action"].get("factor")
    return episode
