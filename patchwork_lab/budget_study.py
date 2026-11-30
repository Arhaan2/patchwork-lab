"""Evaluate the frozen clue-guided locator with a hard group-check budget."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

from . import group_choice_study as group
from . import localization_study as previous
from . import scale_study as scale
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .group_choice_env import GROUP_CHOICE_VERSION, GroupChoiceEnv
from .localization_env import EXPORTS, GROUP_BUDGET

FORMAT = "patchwork-budget-aware-study-v1"
ORIGINAL = group.TEST
FRESH = range(9000, 9064)
WINDOWS = {"original": ORIGINAL, "fresh": FRESH}
LOCATORS = ("guarded", "halving")
# Previously released group-choice calibration, including the training seed manifest.
LOCATOR_DIGEST = "337a02176b505a8082d91a78504f64a913481661286afea9881683eee39ac5c2"


def group_counts(branch):
    return dict(
        group=branch["group"],
        label=branch["label"],
        tested_count=branch["if_failed"],
        complement_count=branch["if_healthy"],
    )


def rejection_replay(split, seed, index, run, repairs):
    step = run["checks"][index]
    guard = step["guard"]
    checks = [
        dict(
            check=i,
            **group_counts(s["guard"]["chosen"]),
            failed=s["observation"]["data"]["failed"],
            retained_count=len(s["retained"]),
        )
        for i, s in enumerate(run["checks"], 1)
    ]
    return dict(
        split=split,
        seed=seed,
        check=index + 1,
        clue=step["clue"],
        capacity=guard["capacity"],
        checks_left_after=guard["checks_left"] - 1,
        before_count=len(step["before"]),
        proposed=group_counts(guard["preferred"]),
        chosen=group_counts(guard["chosen"]),
        failed=checks[index]["failed"],
        retained_count=len(step["retained"]),
        checks=checks,
        export=run["export"],
        located=run["located"],
        repairs=repairs,
    )


def compare(models, checkpoint, split, seeds=None):
    window = WINDOWS[split]
    seeds = tuple(window if seeds is None else seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(window):
        raise ValueError("Use distinct, ascending seeds from the designated evaluation split.")
    names = (*LOCATORS, "trained") if split == "original" else LOCATORS
    cases, replay = [], None
    for seed in seeds:
        case = dict(seed=seed, locators={})
        opening = None
        for name in names:
            env = GroupChoiceEnv()
            initial, _ = env.reset(seed, member=MEMBERS[0])
            if opening is not None and initial != opening:
                raise ValueError("Paired locators received different public batches.")
            opening = initial
            run = group.locate(
                env, initial, checkpoint, "budget_aware" if name == "guarded" else name
            )
            checks = run["checks"]
            if name == "trained":
                case["unguarded"] = dict(located=run["located"], checks=len(checks))
                continue
            row = dict(
                located=run["located"],
                checks=len(checks),
                remaining=len(run["remaining"]),
                groups=[s["action"]["group"] for s in checks],
                repairs={
                    agent: group.repair_scores(group.repair_pair(seed, models[agent], run))
                    for agent in scale.AGENTS
                },
            )
            case["locators"][name] = row
            if name == "guarded":
                row["rejected_checks"] = [
                    i for i, s in enumerate(checks, 1) if s["guard"]["rejected"]
                ]
                if replay is None and row["rejected_checks"]:
                    replay = rejection_replay(
                        split, seed, row["rejected_checks"][0] - 1, run, row["repairs"]
                    )
        cases.append(case)

    totals = {name: group.locator_summary(cases, name) for name in LOCATORS}
    deltas = [
        c["locators"]["halving"]["checks"] - c["locators"]["guarded"]["checks"] for c in cases
    ]
    scores = dict(
        layouts=len(cases),
        manifest_sha256=scale.digest(list(seeds)),
        locators=totals,
        checks_saved=sum(deltas),
        cost_comparison=dict(
            fewer=sum(d > 0 for d in deltas), equal=deltas.count(0), more=sum(d < 0 for d in deltas)
        ),
        rejected_checks=sum(len(c["locators"]["guarded"]["rejected_checks"]) for c in cases),
        layouts_with_rejections=sum(
            bool(c["locators"]["guarded"]["rejected_checks"]) for c in cases
        ),
        first_rejection={k: replay[k] for k in ("seed", "check")} if replay else None,
        cases=cases,
    )
    if split == "original":
        misses = [c for c in cases if not c["unguarded"]["located"]]
        scores["unguarded"] = dict(
            located=len(cases) - len(misses),
            checks=sum(c["unguarded"]["checks"] for c in cases),
            missed_seeds=[c["seed"] for c in misses],
            recovered_seeds=[
                c["seed"]
                for c in misses
                if all(r["pairs"] for r in c["locators"]["guarded"]["repairs"].values())
            ],
        )
    return scores, replay


def artifacts():
    checkpoint = group.fit_locator()
    if scale.digest(checkpoint) != LOCATOR_DIGEST:
        raise ValueError("The locator differs from the released group-choice calibration.")
    models = previous.repair_checkpoints()
    agents = {
        name: dict(
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for name, model in models.items()
    }
    scores, replay = {}, None
    for split in WINDOWS:
        scores[split], first = compare(models, checkpoint, split)
        if replay is None:
            replay = first
    if scale.digest(checkpoint) != LOCATOR_DIGEST or any(
        scale.digest(models[name]) != agent["checkpoint_sha256"] for name, agent in agents.items()
    ):
        raise ValueError("Evaluation changed a frozen policy.")
    fresh = scores["fresh"]
    report = dict(
        format=FORMAT,
        generator_version=GROUP_CHOICE_VERSION,
        config=dict(
            original_seed_range=[ORIGINAL.start, ORIGINAL.stop - 1],
            fresh_seed_range=[FRESH.start, FRESH.stop - 1],
            training_seed_range=[group.TRAIN.start, group.TRAIN.stop - 1],
            exports_per_layout=EXPORTS,
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            members=list(MEMBERS),
            selection_order=(
                "Original then fresh, ascending seed then first rejected preferred group."
            ),
        ),
        locator={**checkpoint, "checkpoint_sha256": LOCATOR_DIGEST},
        agents=agents,
        scores=scores,
        replay_selection={k: replay[k] for k in ("split", "seed", "check")} if replay else None,
        scale_criterion_met=(
            fresh["checks_saved"] > 0
            and all(
                r["pairs"] == len(FRESH) for r in fresh["locators"]["guarded"]["repairs"].values()
            )
        ),
    )
    browser_scores = {
        split: {k: v for k, v in s.items() if k != "cases"} for split, s in scores.items()
    }
    return report, {**report, "scores": browser_scores, "replay": replay}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository or output root")
    parser.add_argument(
        "--check", action="store_true", help="reproduce and compare published bytes"
    )
    parser.add_argument("--metadata", type=Path, help="write timing, runtime and artifact hashes")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("write execution metadata only when recording a run")
    start = time.perf_counter()
    report, browser = artifacts()
    files = {
        "benchmarks/budget-v1.json": json.dumps(report, indent=2) + "\n",
        "site/budget-data.js": "globalThis.PATCHWORK_BUDGET = " + json_line(browser) + ";\n",
    }
    for name, value in files.items():
        path = args.root / name
        if args.check:
            if not path.is_file() or path.read_bytes() != value.encode():
                parser.exit(1, f"Budget-aware artifact differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value.encode())
    if args.metadata:
        args.metadata.write_text(
            json.dumps(
                dict(
                    format=FORMAT,
                    python=platform.python_version(),
                    os=platform.system(),
                    machine=platform.machine(),
                    device="CPU",
                    elapsed_seconds=round(time.perf_counter() - start, 3),
                    artifact_sha256={
                        k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    print(
        json_line(
            dict(
                checks_saved={split: s["checks_saved"] for split, s in report["scores"].items()},
                replay=report["replay_selection"],
                scale_criterion_met=report["scale_criterion_met"],
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
