"""Reproduce the published training experiment and interactive browser cases."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

from .baseline import run_baseline
from .corpus import CORPUS_VERSION, json_line
from .environment import RepairEnv
from .experiment import ExperimentConfig, evaluate, fit
from .learning import ACTION_LABELS, decision_trial
from .scenarios import GENERATOR_VERSION

STUDY_SEEDS = (17, 61, 109)
BROWSER_TRAIN = 256
BROWSER_TEST = 64


def experiment() -> dict:
    config = ExperimentConfig(policy_seed=STUDY_SEEDS[0])
    runs = []
    for seed in STUDY_SEEDS:
        checkpoint = fit(replace(config, policy_seed=seed))
        runs.append(
            {
                "policy_seed": seed,
                "training": checkpoint["training"],
                "validation_curve": checkpoint["validation_curve"],
                "test": evaluate(checkpoint),
            }
        )
    return {
        "study_version": 1,
        "generator_version": GENERATOR_VERSION,
        "corpus_version": CORPUS_VERSION,
        "configuration": asdict(config),
        "release_policy_seed": STUDY_SEEDS[0],
        "device": "cpu",
        "selection": "Freeze after one pass over training seeds in manifest order.",
        "metric": "Verified repairs with one proposed edit, paired by seed and budget.",
        "interval": (
            "Percentile interval from 1,000 paired bootstrap resamples of test systems "
            "for each fixed policy, RNG seed 314159."
        ),
        "runs": runs,
    }


def browser_bundle(report: dict) -> str:
    config = ExperimentConfig(**report["configuration"])
    release = next(run for run in report["runs"] if run["policy_seed"] == config.policy_seed)
    published = {
        **release["test"]["policies"],
        "policy_seed": config.policy_seed,
        "train_episodes": release["training"]["episodes"],
        "validation_episodes": release["validation_curve"][-1]["episodes"],
    }
    bundle = {
        "version": 1,
        "policy_seed": config.policy_seed,
        "epsilon": config.epsilon,
        "action_labels": list(ACTION_LABELS),
        "published": published,
    }
    for split, limit in (("train", BROWSER_TRAIN), ("test", BROWSER_TEST)):
        trials = []
        for spec in config.cases(split)[:limit]:
            trial = decision_trial(spec, budget=config.budget)
            ref = run_baseline(
                RepairEnv(depth=spec["depth"], leaves=spec["leaves"], budget=config.budget),
                spec["seed"],
                collect_trace=False,
            )
            trial["reference"] = {"success": ref["success"], "steps": ref["steps"]}
            trials.append(trial)
        bundle[split] = trials
    return "window.PATCHWORK_TRAINING = " + json_line(bundle) + ";\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify both published artifacts byte for byte"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="source checkout containing benchmarks/ and site/",
    )
    args = parser.parse_args()
    report = experiment()
    outputs = {
        args.root / "benchmarks" / "learning-v1.json": json.dumps(report, indent=2) + "\n",
        args.root / "site" / "training-data.js": browser_bundle(report),
    }
    for path, content in outputs.items():
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode("utf-8"):
                parser.exit(1, f"Study artifact differs: {path}\n")
        else:
            path.write_bytes(content.encode("utf-8"))
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
