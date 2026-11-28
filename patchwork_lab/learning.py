"""A contextual bandit that learns which local source edit to submit to RepairEnv.

Inspection and evidence collection are fixed. Each episode permits one repair choice;
after a rejected submission the policy stops even if the environment permits retries.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from copy import deepcopy

from .corpus import specifications
from .environment import JsonObject, RepairEnv

ACTIONS = ("set-limit", "upper-bound", "lower-bound")
ACTION_LABELS = ("Set the declared limit", "Use an upper bound", "Use a lower bound")
CONTEXT_FAMILIES = ("retention", "review-age", "evidence-quorum", "label-redaction")
CONTEXTS = {f"{family}:{match}" for family in CONTEXT_FAMILIES for match in ("same", "different")}
DEFAULT_EPSILON = 0.15
_LIMIT = re.compile(r"\b\d+\b")
_BOUND = re.compile(r"\b(?:min|max)(?=\()|<=|>=|==|<|>")


class PolicyRng:
    """32-bit generator shared with the offline browser workbench."""

    def __init__(self, seed: int):
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise ValueError("Policy seed must be an integer in [0, 4294967295].")
        self.state = seed

    def random(self) -> float:
        self.state = (1664525 * self.state + 1013904223) % 2**32
        return self.state / 2**32


class Bandit:
    """Counts and terminal reward sums per observable context and action.

    Reward sums use integer cents. An unseen action has value zero. The lowest
    action index wins ties. Greedy evaluation never creates or modifies a row.
    """

    def __init__(self) -> None:
        self._contexts: dict[str, dict[str, list[int]]] = {}

    def choose(self, context: str, *, epsilon: float = 0, rng: PolicyRng | None = None) -> int:
        if context not in CONTEXTS:
            raise ValueError("Unknown policy context.")
        if type(epsilon) not in (float, int) or not math.isfinite(epsilon) or not 0 <= epsilon <= 1:
            raise ValueError("Epsilon must be a number between 0 and 1.")
        if epsilon:
            if rng is None:
                raise ValueError("Exploration requires a seeded policy RNG.")
            if rng.random() < epsilon:
                return int(rng.random() * len(ACTIONS))
        row = self._contexts.get(context)
        if row is None:
            return 0
        counts, sums = row["counts"], row["reward_sums"]
        return max(range(len(ACTIONS)), key=lambda i: sums[i] / counts[i] if counts[i] else 0)

    def observe(self, context: str, action: int, reward: float) -> None:
        if context not in CONTEXTS or type(action) is not int or not 0 <= action < len(ACTIONS):
            raise ValueError("Unknown context or repair action.")
        if type(reward) not in (float, int) or reward not in (1.0, -0.05):
            raise ValueError("An update requires the reward from a graded repair submission.")
        row = self._contexts.setdefault(
            context, {"counts": [0] * len(ACTIONS), "reward_sums": [0] * len(ACTIONS)}
        )
        row["counts"][action] += 1
        row["reward_sums"][action] += round(100 * reward)

    def to_dict(self) -> dict:
        return {"version": 1, "contexts": deepcopy(self._contexts)}

    @classmethod
    def from_dict(cls, payload: object) -> Bandit:
        if not isinstance(payload, dict) or set(payload) != {"version", "contexts"}:
            raise ValueError("Invalid policy checkpoint.")
        if type(payload["version"]) is not int or payload["version"] != 1:
            raise ValueError("Unsupported policy version.")
        rows = payload["contexts"]
        if not isinstance(rows, dict) or not rows.keys() <= CONTEXTS:
            raise ValueError("Invalid policy contexts.")
        for row in rows.values():
            if not isinstance(row, dict) or set(row) != {"counts", "reward_sums"}:
                raise ValueError("Invalid policy row.")
            if not all(isinstance(v, list) and len(v) == len(ACTIONS) for v in row.values()):
                raise ValueError("Invalid number of repair actions.")
            for count, total in zip(row["counts"], row["reward_sums"], strict=True):
                if type(count) is not int or type(total) is not int or not 0 <= count <= 2**53 - 1:
                    raise ValueError("Invalid policy counts or rewards.")
                # A successful choice contributes 100 cents and a failure costs five.
                if not -5 * count <= total <= 100 * count or (total + 5 * count) % 105:
                    raise ValueError("Reward sum is inconsistent with the observation count.")
        policy = cls()
        policy._contexts = deepcopy(rows)
        return policy


def _edits(record: dict) -> tuple[str, tuple[str, ...]]:
    """Construct three edits from the inspected module, without knowing which passes."""
    source = record["source"]
    contract = record["contract"]
    limits = _LIMIT.findall(source)
    operations = _BOUND.findall(source)
    if len(limits) != 1 or len(operations) != 1:
        raise ValueError("This policy requires a single threshold and one bounded operation.")
    parameter = contract["parameter"]
    context = f"{contract['family']}:{'same' if int(limits[0]) == parameter else 'different'}"
    upper, lower = ("min", "max") if operations[0] in ("min", "max") else ("<=", ">=")
    return context, (
        _LIMIT.sub(str(parameter), source),
        _BOUND.sub(upper, source),
        _BOUND.sub(lower, source),
    )


def _rollout(
    spec: dict, choose: Callable[[str], int], budget: int, collect_trace: bool
) -> JsonObject:
    env = RepairEnv(depth=spec["depth"], leaves=spec["leaves"], budget=budget)
    initial, initial_info = env.reset(spec["seed"])
    report = initial["data"]
    observation, info = initial, initial_info
    total = 0.0
    terminated = truncated = False
    trace: list[dict] = []

    def step(action: dict) -> float:
        nonlocal observation, info, total, terminated, truncated
        observation, reward, terminated, truncated, info = env.step(action)
        total += reward
        if collect_trace:
            trace.append(
                {
                    "action": action,
                    "observation": observation,
                    "reward": reward,
                    "terminated": terminated,
                    "truncated": truncated,
                    "info": info,
                }
            )
        return reward

    component = report["component"]
    lineage: list[str] = []
    context = choice = source = edit = parameter = owner = submission_reward = None
    checks = failures = 0
    while not truncated:
        step({"type": "inspect", "component": component})
        record = observation["data"]
        lineage.append(component)
        if record["source"] is None:
            component = record["parent"]
            continue
        owner, source, parameter = component, record["source"], record["contract"]["parameter"]
        context, candidates = _edits(record)
        if truncated:
            break
        choice = choose(context)
        edit = candidates[choice]
        patch = {"component": owner, "source": edit}
        step({"type": "check", "component": lineage[0], "patch": patch})
        if not truncated:
            # Always submit the chosen edit, even if its preview failed. Only this
            # graded action supplies a learning reward, on exactly one arm.
            submission_reward = step({"type": "submit", **patch, "evidence": lineage})
            if observation["event"] != "submission" or "checks" not in observation["data"]:
                raise RuntimeError("Repair did not reach the behavioral grader.")
            checks = observation["data"]["checks"]
            failures = observation["data"]["failures"]
        break
    return {
        "seed": spec["seed"],
        "split": spec["split"],
        "family": report["family"],
        "context": context,
        "action": choice,
        "source": source,
        "edit": edit,
        "component": report["component"],
        "owner": owner,
        "parameter": parameter,
        "success": info["success"],
        "steps": info["steps"],
        "total_reward": round(total, 6),
        "submission_reward": submission_reward,
        "checks": checks,
        "failures": failures,
        "terminated": terminated,
        "truncated": truncated,
        "stopped": not (terminated or truncated),
        "initial": initial,
        "initial_info": initial_info,
        "trace": trace,
    }


def run_policy(
    spec: dict,
    policy: Bandit,
    *,
    train: bool = False,
    rng: PolicyRng | None = None,
    epsilon: float = DEFAULT_EPSILON,
    budget: int = 24,
    collect_trace: bool = False,
) -> JsonObject:
    """Play one actual environment episode; update only on a training submission."""
    if train:
        actual_split = next(specifications(start=spec["seed"], count=1))["split"]
        if spec["split"] != "train" or actual_split != "train":
            raise ValueError("Only training-split seeds may update a policy.")
    result = _rollout(
        spec,
        lambda context: policy.choose(context, epsilon=epsilon if train else 0, rng=rng),
        budget,
        collect_trace,
    )
    if train and result["submission_reward"] is not None:
        policy.observe(result["context"], result["action"], result["submission_reward"])
    return result


def decision_trial(spec: dict, *, budget: int = 24) -> dict:
    """Record the result of each one-shot repair on independent resets of one seed.

    This is a browser export for the bounded decision. Online training does not
    run this function or observe counterfactual outcomes.
    """
    outcomes = []
    for index in range(len(ACTIONS)):
        result = _rollout(spec, lambda _, selected=index: selected, budget, False)
        if result["submission_reward"] is None:
            raise ValueError("Action budget was exhausted before a graded repair submission.")
        outcomes.append(
            {
                "action": index,
                "source": result["edit"],
                "reward": result["submission_reward"],
                "success": result["success"],
                "steps": result["steps"],
                "total_reward": result["total_reward"],
                "checks": result["checks"],
                "failures": result["failures"],
            }
        )
    report = result["initial"]["data"]
    return {
        "seed": spec["seed"],
        "split": spec["split"],
        "depth": spec["depth"],
        "leaves": spec["leaves"],
        "family": result["family"],
        "context": result["context"],
        "source": result["source"],
        "parameter": result["parameter"],
        "component": result["component"],
        "owner": result["owner"],
        "fixture": report["fixture"],
        "actual": report["actual"],
        "expected": report["expected"],
        "outcomes": outcomes,
    }
