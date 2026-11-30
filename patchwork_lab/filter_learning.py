"""Learn to write a tenant filter from terminal rewards on paired synthetic exports."""

from __future__ import annotations

import ast
import random

from . import membership_policy
from .budget_study import LOCATOR_DIGEST
from .consumer_env import MEMBERS
from .filter_env import FilterEnv
from .revision_learning import mean
from .scale_study import digest
from .tenant_policy import TenantInvestigator
from .transfer_study import CHECKPOINTS, run_repair

FORMAT = "patchwork-tenant-filter-writer-v1"
TRAIN = range(38000, 38064)
POLICY_SEED = 17

OWNER_TESTS = ("owner == requester", "owner != requester")
GRANT_TESTS = ("owner in grants", "owner not in grants")
EXPRESSIONS = (
    "True",
    "False",
    *OWNER_TESTS,
    *GRANT_TESTS,
    "requester in grants",
    "requester not in grants",
    *(
        f"{left} {op} {right}"
        for left in OWNER_TESTS
        for op in ("and", "or")
        for right in GRANT_TESTS
    ),
)


def write_source(installed_source, expression):
    """Replace the inspected inclusion function's return expression with the selected program."""
    if expression not in EXPRESSIONS:
        raise ValueError("Unknown filter expression.")
    module = ast.parse(installed_source)
    match module.body:
        case [ast.FunctionDef(name="include", body=[ast.Return() as result])]:
            result.value = ast.parse(expression, mode="eval").body
        case _:
            raise ValueError("Expected a single include function returning a predicate.")
    return ast.unparse(module) + "\n"


class FilterInvestigator(TenantInvestigator):
    def __init__(self, model, expression):
        super().__init__(model["policy"], "trained")
        self.expression = expression

    def select_edit(self):
        return "source"

    def patch(self, report, binding, consumer):
        scope, submission = super().patch(report, binding, consumer)
        submission["source"] = write_source(self.source["source"], self.expression)
        self.decisions.append(("filter:return", self.expression))
        return scope, submission


def _parent(model):
    fingerprint = digest(model)
    if fingerprint not in CHECKPOINTS.values():
        raise ValueError("Use a released level-eight or scale-trained repair checkpoint.")
    return fingerprint


def fit(model, locator, seeds=TRAIN):
    """Explore one expression on both members of a pair. Update only from submission rewards."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct ascending seeds from the filter-writer training split.")
    fingerprint = _parent(model)
    if digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Use the released one-clue locator.")
    rng = random.Random(f"{POLICY_SEED}:{fingerprint}")
    scores = {expression: [0, 0] for expression in EXPRESSIONS}
    passed = 0
    for seed in seeds:
        fewest = min(count for count, _ in scores.values())
        expression = rng.choice([e for e in EXPRESSIONS if scores[e][0] == fewest])
        for member in MEMBERS:
            env = FilterEnv()
            opening, _ = env.reset(seed, member=member)
            located = membership_policy.locate(env, opening, locator)
            if not located["located"]:
                raise ValueError("The frozen locator missed the training export.")
            episode = run_repair(
                env, located["selection"]["observation"], FilterInvestigator(model, expression)
            )
            terminal = episode["trace"][-1]
            if terminal["action"].get("edit") != "source" or terminal["reward"] not in (-1, 1):
                raise ValueError("Training needs a graded filter source submission.")
            scores[expression][0] += 1
            scores[expression][1] += int(terminal["reward"])
            passed += int(episode["success"])
    if fingerprint != digest(model) or digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Filter training changed a frozen parent.")
    return dict(
        format=FORMAT,
        base_checkpoint_sha256=fingerprint,
        locator_sha256=LOCATOR_DIGEST,
        scores=scores,
        training=dict(
            seed_range=[seeds[0], seeds[-1]],
            manifest_sha256=digest(list(seeds)),
            layouts=len(seeds),
            episodes=len(seeds) * len(MEMBERS),
            passed=passed,
            policy_seed=POLICY_SEED,
            exploration="One least-tried expression per pair, with lineage-seeded tie breaks.",
            reward="Native terminal filter-submission reward on each member.",
        ),
    )


def repair(env, initial, model, writer):
    """Run a frozen investigator and its trained filter writer on public observations."""
    if (
        writer.get("format") != FORMAT
        or writer.get("base_checkpoint_sha256") != _parent(model)
        or writer.get("locator_sha256") != LOCATOR_DIGEST
    ):
        raise ValueError("Use the filter writer fitted to this frozen checkpoint.")
    scores = writer["scores"]
    if set(scores) != set(EXPRESSIONS) or any(row[0] <= 0 for row in scores.values()):
        raise ValueError("Each filter expression needs a training reward.")
    expression = max(EXPRESSIONS, key=lambda key: mean(scores[key]))
    return run_repair(env, initial, FilterInvestigator(model, expression))
