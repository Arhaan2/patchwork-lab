"""Choose a telemetry unit contract from published schema references and terminal feedback."""

from __future__ import annotations

import random

from . import factor_learning, membership_policy
from .budget_study import LOCATOR_DIGEST
from .consumer_env import MEMBERS
from .governing_env import GoverningEnv
from .revision_learning import mean
from .scale_study import digest
from .transfer_study import CHECKPOINTS, run_repair

FORMAT = "patchwork-governing-contract-policy-v1"
TRAIN = range(25000, 25128)
POLICY_SEED = 17
RELATIONS = ("same_schema", "different_schema")
FACTOR_CHECKPOINTS = {
    "frozen": "96b4417bc55a158a9c86f032682d1e00cff9cef1e8d3a31a15032c779369e283",
    "fresh": "eb583256056d9e59e7a5a00d1664a134a1c21af2525351fb9934b64a6ef9b2f4",
}


def _parents(model, direction, factor):
    base_hash, direction_hash = factor_learning._parents(model, direction)
    factor_hash = digest(factor)
    if not any(
        base_hash == base and factor_hash == FACTOR_CHECKPOINTS[agent]
        for agent, base in CHECKPOINTS.items()
    ):
        raise ValueError("Use the matching frozen factor-edit checkpoint.")
    return dict(
        base_checkpoint_sha256=base_hash,
        direction_checkpoint_sha256=direction_hash,
        factor_checkpoint_sha256=factor_hash,
        locator_sha256=LOCATOR_DIGEST,
    )


def _links(record):
    return record["contract_options"] if "contract_options" in record else record["links"]


class GoverningInvestigator(factor_learning.FactorInvestigator):
    def __init__(self, model, direction, factor, row, *, exploration=None):
        super().__init__(model, direction, factor["rows"])
        self.link_row = row
        self.link_exploration = exploration
        self.consumer = None
        self.governing_decision = None

    def select(self, record):
        if "contract_options" not in record:
            return super().select(record)
        options = record["contract_options"]
        schemas = [option["schema"] for option in options]
        matches = [schema == record["active_schema"] for schema in schemas]
        if len(matches) != 2 or sum(matches) != 1:
            raise ValueError("The consumer must publish one matching and one alternative schema.")
        if self.link_exploration is None:
            if any(self.link_row[key][0] <= 0 for key in RELATIONS):
                raise ValueError("Each contract relationship must have a training reward.")
            relation = max(RELATIONS, key=lambda key: mean(self.link_row[key]))
        else:
            least = min(self.link_row[key][0] for key in RELATIONS)
            relation = self.link_exploration.choice(
                [key for key in RELATIONS if self.link_row[key][0] == least]
            )
        index = matches.index(relation == "same_schema")
        self.consumer = record
        self.governing_decision = dict(
            consumer=record["component"],
            active_schema=record["active_schema"],
            candidates=options,
            component=options[index]["component"],
            schema=schemas[index],
            relation=relation,
        )
        self.decisions.append(("contract_link", relation))
        return index

    def describe(self, record, component):
        if "contract_options" in record:
            return self.governing_decision
        return super().describe(record, component)

    def patch(self, report, binding, record):
        if self.consumer is None:
            return super().patch(report, binding, record)
        decision = self.governing_decision
        if (
            record["kind"] != "unit_contract"
            or record["component"] != decision["component"]
            or record["schema"] != decision["schema"]
        ):
            raise ValueError("The inspected contract differs from the selected reference.")
        # The parent edit policy consumes exactly the inspected contract. Scope still
        # comes from the original report and the inheriting consumer's expected output.
        self.contract = record["contract"]
        scope, edit = super().patch(report, binding, self.consumer)
        fields = edit if isinstance(edit, dict) else {"edit": edit}
        return scope, {**fields, "citation": record["component"]}


def _episode(env, initial, investigator):
    episode = run_repair(env, initial, investigator, get_links=_links)
    if investigator.mixed_decision is not None:
        episode["mixed_decision"] = investigator.mixed_decision
        episode["factor"] = episode["trace"][-1]["action"].get("factor")
    if investigator.governing_decision is not None:
        episode["governing_decision"] = investigator.governing_decision
    return episode


def fit(model, direction_adapter, factor_adapter, locator, seeds=TRAIN):
    """Credit just the selected relationship using the native submission's reward."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TRAIN):
        raise ValueError(
            "Use distinct, ascending layouts from the governing-contract training split."
        )
    parents = _parents(model, direction_adapter, factor_adapter)
    if digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Use the frozen one-clue locator.")
    row = {key: [0, 0] for key in RELATIONS}
    exploration = random.Random(POLICY_SEED)
    passed = 0
    for seed in seeds:
        for member in MEMBERS:
            env = GoverningEnv()
            opening, _ = env.reset(seed, member=member)
            search = membership_policy.locate(env, opening, locator)
            if not search["located"]:
                raise ValueError("The frozen one-clue locator failed to locate the export.")
            investigator = GoverningInvestigator(
                model, direction_adapter, factor_adapter, row, exploration=exploration
            )
            episode = _episode(env, search["selection"]["observation"], investigator)
            if not episode["submitted"] or investigator.governing_decision is None:
                raise ValueError("Training failed to inspect a contract and submit a patch.")
            reward = episode["trace"][-1]["reward"]
            if reward not in (-1, 1):
                raise ValueError("Expected a native terminal submission reward of +1 or -1.")
            relation = investigator.governing_decision["relation"]
            row[relation][0] += 1
            row[relation][1] += int(reward)
            passed += int(episode["success"])
    if (
        _parents(model, direction_adapter, factor_adapter) != parents
        or digest(locator) != LOCATOR_DIGEST
    ):
        raise ValueError("Training changed a frozen input.")
    return dict(
        format=FORMAT,
        **parents,
        relations=list(RELATIONS),
        row=row,
        training=dict(
            seed_range=[seeds[0], seeds[-1]],
            manifest_sha256=digest(list(seeds)),
            layouts=len(seeds),
            episodes=len(seeds) * len(MEMBERS),
            passed=passed,
            policy_seed=POLICY_SEED,
            exploration="Least-tried schema relationship with seeded random tie breaks.",
            reward="Native terminal reward for a behavioral repair with the governing citation.",
        ),
    )


def repair(env, initial, model, direction_adapter, factor_adapter, adapter):
    parents = _parents(model, direction_adapter, factor_adapter)
    if (
        adapter["format"] != FORMAT
        or adapter["relations"] != list(RELATIONS)
        or any(adapter.get(key) != value for key, value in parents.items())
    ):
        raise ValueError("The governing-contract policy belongs to different frozen inputs.")
    investigator = GoverningInvestigator(model, direction_adapter, factor_adapter, adapter["row"])
    return _episode(env, initial, investigator)
