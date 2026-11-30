"""Fit an arithmetic-expression writer to native telemetry repair rewards."""

from __future__ import annotations

import ast
import random

from . import governing_learning, membership_policy
from .budget_study import LOCATOR_DIGEST
from .consumer_env import MEMBERS
from .governing_scale_study import GOVERNING_CHECKPOINTS
from .revision_learning import mean
from .scale_study import digest
from .source_env import SourcePatchEnv

FORMAT = "patchwork-telemetry-source-writer-v1"
TRAIN = range(32000, 32064)
POLICY_SEED = 17
OPERATORS = {"+": ast.Add, "-": ast.Sub, "*": ast.Mult, "//": ast.FloorDiv}
# Each program chooses its operands, their order, and an integer operator.
# The symbols refer to public data. A checkpoint contains no layout IDs or numeric answers.
EXPRESSIONS = tuple(
    sorted(
        f"{left} {operator} {right}"
        for scale in ("installed", "contract")
        for left, right in (("input", scale), (scale, "input"))
        for operator in OPERATORS
    )
)


def _parents(model, direction, factor, governing):
    lineage = governing_learning._parents(model, direction, factor)
    fingerprint = digest(governing)
    if fingerprint not in GOVERNING_CHECKPOINTS.values() or any(
        governing.get(key) != value for key, value in lineage.items()
    ):
        raise ValueError("Use the matching released governing-contract checkpoint.")
    return {**lineage, "governing_checkpoint_sha256": fingerprint}


def write_source(original, contract, expression):
    """Replace the return expression of the inspected telemetry module with a composed AST."""
    module = ast.parse(original)
    (definition,) = [node for node in module.body if isinstance(node, ast.FunctionDef)]
    (assignment,) = [node for node in module.body if isinstance(node, ast.Assign)]
    (scale_name,) = assignment.targets
    (argument,) = definition.args.args
    (result,) = definition.body
    if (
        definition.name != "convert"
        or not isinstance(scale_name, ast.Name)
        or not isinstance(result, ast.Return)
    ):
        raise ValueError("The inspected converter is outside the writer's source grammar.")
    if expression not in EXPRESSIONS:
        raise ValueError("Unknown arithmetic-expression production.")
    left, operator, right = expression.split()
    terminals = {
        "input": ast.Name(id=argument.arg, ctx=ast.Load()),
        "installed": ast.Name(id=scale_name.id, ctx=ast.Load()),
        "contract": ast.Constant(value=contract["fine_per_coarse"]),
    }
    result.value = ast.BinOp(left=terminals[left], op=OPERATORS[operator](), right=terminals[right])
    if "installed" not in (left, right):
        module.body.remove(assignment)
    return ast.unparse(module) + "\n"


class SourceInvestigator(governing_learning.GoverningInvestigator):
    """Keep the governing investigation and scope choice, with a learned source-writing head."""

    def __init__(self, model, direction, factor, governing, scores, exploration=None):
        super().__init__(model, direction, factor, governing["row"])
        self.expression_scores = scores
        self.exploration_rng = exploration
        self.source_decision = None

    def select_edit(self):
        scores = self.expression_scores
        if self.exploration_rng is None:
            if set(scores) != set(EXPRESSIONS) or any(scores[key][0] <= 0 for key in EXPRESSIONS):
                raise ValueError("Each expression production needs a training reward.")
            expression = max(EXPRESSIONS, key=lambda key: mean(scores[key]))
        else:
            least = min(scores[key][0] for key in EXPRESSIONS)
            expression = self.exploration_rng.choice(
                [key for key in EXPRESSIONS if scores[key][0] == least]
            )
        source = write_source(self.source["source"], self.contract, expression)
        self.decisions.append(("source:return", expression))
        self.source_decision = dict(
            expression=expression,
            module_record=self.source["component"],
            contract_record=self.governing_decision["component"],
        )
        return {"edit": "source", "source": source}


def _episode(env, initial, investigator):
    episode = governing_learning._episode(env, initial, investigator)
    episode["source_decision"] = investigator.source_decision
    return episode


def fit(model, direction, factor, governing, locator, seeds=TRAIN):
    """Explore one program per episode. Credit the emitted expression with its terminal reward."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct, ascending layouts from the source-writer training split.")
    lineage = _parents(model, direction, factor, governing)
    if digest(locator) != LOCATOR_DIGEST:
        raise ValueError("Use the released one-clue locator.")
    scores = {key: [0, 0] for key in EXPRESSIONS}
    exploration = random.Random(POLICY_SEED)
    passed = 0
    for seed in seeds:
        for member in MEMBERS:
            env = SourcePatchEnv()
            initial, _ = env.reset(seed, member=member)
            search = membership_policy.locate(env, initial, locator)
            if not search["located"]:
                raise ValueError("The frozen locator missed a training export.")
            investigator = SourceInvestigator(
                model, direction, factor, governing, scores, exploration
            )
            episode = _episode(env, search["selection"]["observation"], investigator)
            final = episode["trace"][-1]
            if final["action"].get("edit") != "source" or final["reward"] not in (-1, 1):
                raise ValueError("A training episode needs a graded source submission.")
            row = scores[episode["source_decision"]["expression"]]
            row[0] += 1
            row[1] += int(final["reward"])
            passed += int(episode["success"])
    if (
        _parents(model, direction, factor, governing) != lineage
        or digest(locator) != LOCATOR_DIGEST
    ):
        raise ValueError("Source training changed a frozen parent.")
    return dict(
        format=FORMAT,
        **lineage,
        scores=scores,
        training=dict(
            seed_range=[seeds[0], seeds[-1]],
            manifest_sha256=digest(list(seeds)),
            layouts=len(seeds),
            episodes=len(seeds) * len(MEMBERS),
            passed=passed,
            policy_seed=POLICY_SEED,
            exploration="Least-tried expression with seeded tie breaks.",
            reward="Native terminal source-submission reward.",
        ),
    )


def repair(env, initial, model, direction, factor, governing, writer):
    lineage = _parents(model, direction, factor, governing)
    if writer.get("format") != FORMAT or any(writer.get(k) != v for k, v in lineage.items()):
        raise ValueError("Use the source writer fitted to these frozen checkpoints.")
    investigator = SourceInvestigator(model, direction, factor, governing, writer["scores"])
    return _episode(env, initial, investigator)
