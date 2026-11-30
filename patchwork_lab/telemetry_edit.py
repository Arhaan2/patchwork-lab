"""Learn a telemetry edit from native terminal rewards with all released decisions frozen."""

from __future__ import annotations

import random

from . import consumer_learning, membership_policy
from .budget_study import LOCATOR_DIGEST
from .consumer_env import MEMBERS
from .localization_study import handoff
from .revision_learning import empty, mean
from .scale_study import digest
from .telemetry_env import TelemetryEnv
from .telemetry_stream.converters import OPERATORS
from .transfer_study import CHECKPOINTS, run_repair

FORMAT = "patchwork-telemetry-edit-v1"
TRAIN = range(20000, 20128)
POLICY_SEED = 17
ACTIONS = tuple(OPERATORS)


class EditInvestigator(consumer_learning.Investigator):
    """Use the old navigation, ownership and retention decisions on both codebases."""

    def __init__(self, base, rows, *, explore=None):
        super().__init__(base["policy"], "trained")
        self.rows = rows
        self.explore = explore

    def select_edit(self):
        operation = self.source["operation"]
        if operation not in ACTIONS:
            return super().select_edit()
        if set(self.source["available_edits"]) != set(ACTIONS):
            raise ValueError("The converter offers a different set of edits.")
        key = "edit:" + operation
        row = self.rows[key]
        if self.explore is None:
            if not all(visits for visits, _ in row):
                raise ValueError("A telemetry edit was never tried during training.")
            choice = max(range(len(row)), key=lambda index: mean(row[index]))
        else:
            # Each action gets equal exposure within an installed operation. Randomize ties
            # so the first member of each training pair is not always assigned the same edit.
            least = min(visits for visits, _ in row)
            available = [i for i, (visits, _) in enumerate(row) if visits == least]
            choice = self.explore.choice(available)
        self.decisions.append((key, choice))
        return ACTIONS[choice]


def fit(model, locator, seeds=TRAIN):
    """Explore only the two conversion edits, crediting each actual submission's reward."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct, ascending seeds from the telemetry training split.")
    base_hash = digest(model)
    if base_hash not in CHECKPOINTS.values() or digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Use the released repair agent and one-clue locator.")
    rows = empty(tuple("edit:" + operation for operation in ACTIONS))
    rng = random.Random(POLICY_SEED)
    passed = 0
    for seed in seeds:
        batch = TelemetryEnv()
        opening, _ = batch.reset(seed, member=MEMBERS[0])
        search = membership_policy.locate(batch, opening, locator)
        if not search["located"]:
            raise ValueError("The training locator could not open the failed export.")
        for member in MEMBERS:
            env, initial = handoff(seed, member, search, env_type=TelemetryEnv)
            investigator = EditInvestigator(model, rows, explore=rng)
            episode = run_repair(env, initial, investigator)
            if not episode["submitted"]:
                raise ValueError("The training episode did not produce a native edit submission.")
            key, choice = investigator.decisions[-1]
            reward = episode["trace"][-1]["reward"]
            if reward not in (-1, 1):
                raise ValueError("The conversion grader returned an unexpected terminal reward.")
            rows[key][choice][0] += 1
            rows[key][choice][1] += int(reward)
            passed += int(episode["success"])
    if digest(model) != base_hash or digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Training changed a frozen checkpoint.")
    return dict(
        format=FORMAT,
        base_checkpoint_sha256=base_hash,
        locator_sha256=LOCATOR_DIGEST,
        actions=list(ACTIONS),
        rows=rows,
        training=dict(
            seed_range=[seeds[0], seeds[-1]],
            manifest_sha256=digest(list(seeds)),
            layouts=len(seeds),
            episodes=len(seeds) * len(MEMBERS),
            passed=passed,
            policy_seed=POLICY_SEED,
            exploration="Least-tried legal action per operation with seeded random tie breaks.",
            reward="Native terminal reward, +1 for a passing submission and -1 otherwise.",
        ),
    )


def repair(env, initial, model, adapter):
    """Run the learned edit decision on its own immutable base checkpoint."""
    if (
        adapter["format"] != FORMAT
        or adapter["base_checkpoint_sha256"] != digest(model)
        or adapter["actions"] != list(ACTIONS)
    ):
        raise ValueError("The learned edit checkpoint is incompatible with this repair agent.")
    return run_repair(env, initial, EditInvestigator(model, adapter["rows"]))
