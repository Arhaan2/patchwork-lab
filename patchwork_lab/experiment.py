"""Fit a repair policy on training seeds and score frozen policies on paired episodes."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

from .baseline import run_baseline
from .corpus import CORPUS_VERSION, json_line, specifications
from .environment import RepairEnv
from .learning import Bandit, PolicyRng, run_policy
from .scenarios import GENERATOR_VERSION

CHECKPOINT_FORMAT = "patchwork-bandit-v1"


@dataclass(frozen=True)
class ExperimentConfig:
    start: int = 0
    count: int = 3000
    depth: str = "mixed"
    leaves: int = 1000
    budget: int = 24
    policy_seed: int = 17
    epsilon: float = 0.15

    def __post_init__(self):
        if any(type(v) is not int for v in (self.start, self.count, self.leaves, self.budget)):
            raise ValueError("start, count, leaves and budget must be integers")
        if not 0 <= self.start < 2**63 or not 1 <= self.count <= 2**63 - self.start:
            raise ValueError("invalid seed window")
        if self.depth not in ("7", "8", "mixed") or not 2 <= self.leaves <= 4096:
            raise ValueError("use depth 7, 8 or mixed and 2..4096 leaves")
        if self.budget < 1:
            raise ValueError("action budget must be positive")
        if type(self.policy_seed) is not int or not 0 <= self.policy_seed < 2**32:
            raise ValueError("policy seed must be a 32-bit unsigned integer")
        if (
            type(self.epsilon) not in (int, float)
            or not isfinite(self.epsilon)
            or not 0 <= self.epsilon <= 1
        ):
            raise ValueError("epsilon must be between 0 and 1")

    def cases(self, split: str) -> list[dict]:
        return list(specifications(self.start, self.count, self.depth, self.leaves, split))


def _signature(cases: list[dict]) -> str:
    digest = hashlib.sha256()
    for case in cases:
        digest.update((json_line(case) + "\n").encode())
    return digest.hexdigest()


def _validation_score(policy: Bandit, cases: list[dict], budget: int) -> dict:
    verified = sum(run_policy(case, policy, budget=budget)["success"] for case in cases)
    return {"verified": verified, "episodes": len(cases)}


def fit(config: ExperimentConfig) -> dict:
    train = config.cases("train")
    if not train:
        raise ValueError("no training episodes in this seed window")
    validation = config.cases("validation")
    policy, rng = Bandit(), PolicyRng(config.policy_seed)
    progress = [{"episodes_seen": 0, **_validation_score(policy, validation, config.budget)}]
    checkpoints = {32, 128, 512, 1024, len(train)}
    verified = 0
    for seen, case in enumerate(train, 1):
        result = run_policy(
            case, policy, train=True, rng=rng, epsilon=config.epsilon, budget=config.budget
        )
        verified += result["success"]
        if seen in checkpoints:
            progress.append(
                {"episodes_seen": seen, **_validation_score(policy, validation, config.budget)}
            )
    return {
        "format": CHECKPOINT_FORMAT,
        "generator_version": GENERATOR_VERSION,
        "corpus_version": CORPUS_VERSION,
        "config": asdict(config),
        "training": {
            "episodes": len(train),
            "verified_during_training": verified,
            "manifest_sha256": _signature(train),
        },
        "validation_curve": progress,
        "policy": policy.to_dict(),
    }


def load_checkpoint(path: Path) -> dict:
    try:
        checkpoint = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"could not read checkpoint {path}: {exc}") from exc
    return checkpoint


def unpack(checkpoint: dict) -> tuple[ExperimentConfig, Bandit]:
    if not isinstance(checkpoint, dict) or (
        checkpoint.get("format"),
        checkpoint.get("generator_version"),
        checkpoint.get("corpus_version"),
    ) != (CHECKPOINT_FORMAT, GENERATOR_VERSION, CORPUS_VERSION):
        raise ValueError("checkpoint format or environment version is incompatible")
    try:
        return ExperimentConfig(**checkpoint["config"]), Bandit.from_dict(checkpoint["policy"])
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f"invalid checkpoint: {exc}") from exc


def save_json(path: Path, data: dict) -> None:
    """Publish a complete checkpoint or scorecard even when replacing a prior file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, indent=2, allow_nan=False) + "\n"
    tmp = NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False)
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            tmp.write(content)
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def paired_interval(wins: int, losses: int, total: int) -> dict:
    """Resample paired binary differences; report percentage points, not relative gains."""
    rng = random.Random(314159)
    differences = [-1] * losses + [0] * (total - wins - losses) + [1] * wins
    deltas = sorted(sum(rng.choices(differences, k=total)) * 100 / total for _ in range(1000))
    return {
        "wins": wins,
        "losses": losses,
        "ties": total - wins - losses,
        "difference_pp": round((wins - losses) * 100 / total, 2),
        "bootstrap_95_pp": [round(deltas[24], 2), round(deltas[974], 2)],
    }


def evaluate(checkpoint: dict, split: str = "test", *, include_cases: bool = False) -> dict:
    if split not in ("validation", "test"):
        raise ValueError("evaluation split must be validation or test")
    config, trained = unpack(checkpoint)
    cases = config.cases(split)
    if not cases:
        raise ValueError(f"no {split} episodes in this seed window")
    untrained = Bandit()
    names = ("trained", "untrained", "reference")
    totals = {name: {"verified": 0, "total_actions": 0} for name in names}
    families = {}
    records = []
    wins = losses = 0
    for spec in cases:
        learned = run_policy(spec, trained, budget=config.budget)
        cold = run_policy(spec, untrained, budget=config.budget)
        env = RepairEnv(depth=spec["depth"], leaves=spec["leaves"], budget=config.budget)
        reference = run_baseline(env, seed=spec["seed"], collect_trace=False)
        family = families.setdefault(learned["family"], dict.fromkeys(("episodes", *names), 0))
        family["episodes"] += 1
        for name, run in zip(names, (learned, cold, reference), strict=True):
            family[name] += int(run["success"])
            totals[name]["verified"] += int(run["success"])
            totals[name]["total_actions"] += run["steps"]
        wins += learned["success"] and not cold["success"]
        losses += cold["success"] and not learned["success"]
        if include_cases:
            records.append(
                {
                    "seed": spec["seed"],
                    "depth": spec["depth"],
                    "family": learned["family"],
                    "trained_action": learned["action"],
                    "untrained_action": cold["action"],
                    "trained": learned["success"],
                    "untrained": cold["success"],
                    "reference": reference["success"],
                }
            )
    for result in totals.values():
        result["episodes"] = len(cases)
    report = {
        "scorecard_version": 1,
        "policy_sha256": hashlib.sha256(json_line(trained.to_dict()).encode()).hexdigest(),
        "configuration": asdict(config),
        "split": split,
        "manifest_sha256": _signature(cases),
        "policies": totals,
        "families": dict(sorted(families.items())),
        "trained_vs_untrained": paired_interval(wins, losses, len(cases)),
    }
    if include_cases:
        report["cases"] = records
    return report
