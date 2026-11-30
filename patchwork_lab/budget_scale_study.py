"""Compare the frozen budget-aware and halving locators on 3,000 new retention layouts."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

from . import budget_study as pilot
from . import group_choice_study as group
from . import localization_study as previous
from . import scale_study as scale
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .group_choice_env import GROUP_CHOICE_VERSION, GroupChoiceEnv
from .localization_env import EXPORTS, GROUP_BUDGET
from .paired_stats import summarize_checks

FORMAT = "patchwork-budget-scale-v1"
TEST = range(10000, 13000)


def first_failure(locations, repairs):
    for name in pilot.LOCATORS:
        location = locations[name]
        if not location["located"] or len(location["remaining"]) != 1:
            return dict(phase="location", locator=name, agent=None, member=None)
        for agent in scale.AGENTS:
            for member in repairs[name][agent]["members"]:
                if not member["success"] or member["sibling_regressions"]:
                    return dict(phase="repair", locator=name, agent=agent, member=member["member"])
    return None


def check_view(number, step):
    before = len(step["before"])
    tested = len(step["tested"])
    remaining = step["observation"]["remaining"]
    view = dict(
        check=number,
        group=step["action"]["group"],
        label=step["label"],
        before_count=before,
        tested_count=tested,
        complement_count=before - tested,
        checks_left_after=remaining,
        capacity=2**remaining,
        failed=step["observation"]["data"]["failed"],
        retained_count=len(step["retained"]),
    )
    if before <= 8:
        view.update(tested_exports=step["tested"], retained_exports=step["retained"])
    return view


def capture(case, locations, repairs, selection):
    return dict(
        selection=selection,
        seed=case["seed"],
        focus_check=case["first_different_check"] if selection == "first_safe_saving" else None,
        clue=locations["guarded"]["initial"]["data"]["clue"],
        checks_saved=case["checks_saved"],
        failure=case["failure"],
        locators={
            name: dict(
                checks=[check_view(i, s) for i, s in enumerate(run["checks"], 1)],
                export=run["export"],
                located=run["located"],
                remaining=len(run["remaining"]),
                repairs=case["locators"][name]["repairs"],
                agents=repairs[name],
            )
            for name, run in locations.items()
        },
    )


def evaluate_pair(seed, models, checkpoint):
    locations, repairs = {}, {}
    case = dict(seed=seed, locators={})
    for name in pilot.LOCATORS:
        env = GroupChoiceEnv()
        initial, _ = env.reset(seed, member=MEMBERS[0])
        mode = "budget_aware" if name == "guarded" else "halving"
        run = group.locate(env, initial, checkpoint, mode)
        locations[name] = run
        pairs = {a: group.repair_pair(seed, models[a], run) for a in scale.AGENTS}
        repairs[name] = pairs
        case["locators"][name] = dict(
            located=run["located"],
            remaining=len(run["remaining"]),
            checks=len(run["checks"]),
            groups=[s["action"]["group"] for s in run["checks"]],
            repairs={a: group.repair_scores(pair) for a, pair in pairs.items()},
        )
    guarded, halving = (locations[n] for n in pilot.LOCATORS)
    difference = group.first_difference(guarded, halving)
    case["first_different_check"] = difference["check"] if difference else None
    case["checks_saved"] = len(halving["checks"]) - len(guarded["checks"])
    case["failure"] = first_failure(locations, repairs)
    case["signal"] = guarded["initial"]["data"]["clue"]["signal"]
    return case, locations, repairs


def verify_saving(seed, locations, checkpoint, check):
    guarded, halving = (locations[n] for n in pilot.LOCATORS)
    step = guarded["checks"][check - 1]
    actual = check_view(check, step)
    if (
        guarded["export"] != halving["export"]
        or step["clue"]["signal"] == "none"
        or actual["group"] == "half"
        or max(actual["tested_count"], actual["complement_count"]) > actual["capacity"]
    ):
        raise ValueError("The recorded saving did not follow a safe clue-guided choice.")
    env = GroupChoiceEnv()
    opening, _ = env.reset(seed, member=MEMBERS[0])
    blind = group.locate(env, opening, checkpoint, "clue_blind")
    if group.first_difference(blind, halving) or blind["export"] != halving["export"]:
        raise ValueError("Masking the clue did not reproduce the halving control.")


def compare(models, checkpoint, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Use ascending, distinct seeds from the 3,000-layout evaluation window.")
    cases = []
    first_miss = first_save = replay = None
    for seed in seeds:
        case, locations, repairs = evaluate_pair(seed, models, checkpoint)
        if first_miss is None and case["failure"]:
            first_miss = dict(seed=seed, **case["failure"])
            replay = capture(case, locations, repairs, "first_failure")
        elif first_save is None and not case["failure"] and case["checks_saved"] > 0:
            check = case["first_different_check"]
            if check is None:
                raise ValueError("The saved check has no differing group.")
            verify_saving(seed, locations, checkpoint, check)
            first_save = dict(seed=seed, check=check)
            if first_miss is None:
                replay = capture(case, locations, repairs, "first_safe_saving")
        cases.append(case)
    return dict(
        layouts=len(seeds),
        manifest_sha256=scale.digest(list(seeds)),
        locators={n: group.locator_summary(cases, n) for n in pilot.LOCATORS},
        paired=summarize_checks(
            (c["locators"]["guarded"]["checks"], c["locators"]["halving"]["checks"]) for c in cases
        ),
        first_failure=first_miss,
        first_saving=first_save,
        cases=cases,
    ), replay


def artifacts():
    checkpoint = group.fit_locator()
    if scale.digest(checkpoint) != pilot.LOCATOR_DIGEST:
        raise ValueError("The locator calibration differs from the pilot.")
    models = previous.repair_checkpoints()
    agents = {
        name: dict(
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for name, model in models.items()
    }
    scores, replay = compare(models, checkpoint)
    if scale.digest(checkpoint) != pilot.LOCATOR_DIGEST or any(
        scale.digest(models[n]) != a["checkpoint_sha256"] for n, a in agents.items()
    ):
        raise ValueError("Evaluation changed a frozen policy.")
    report = dict(
        format=FORMAT,
        generator_version=GROUP_CHOICE_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            members=list(MEMBERS),
            selection_order=(
                "First location or repair failure anywhere in ascending seed order, "
                "guarded before halving, frozen before scale-trained, member A before B. "
                "Otherwise first fully repaired layout on which a safe clue choice saved checks."
            ),
        ),
        locator={**checkpoint, "checkpoint_sha256": pilot.LOCATOR_DIGEST},
        agents=agents,
        scores=scores,
        replay_selection=(
            {k: replay[k] for k in ("selection", "seed", "focus_check", "failure")}
            if replay
            else None
        ),
    )
    return report, {
        **report,
        "scores": {k: v for k, v in scores.items() if k != "cases"},
        "replay": replay,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository or output root")
    parser.add_argument("--check", action="store_true", help="reproduce and compare recorded bytes")
    parser.add_argument("--metadata", type=Path, help="write runtime, elapsed time and hashes")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a run")
    start = time.perf_counter()
    report, browser = artifacts()
    files = {
        "benchmarks/budget-scale-v1.json": json_line(report) + "\n",
        "site/budget-scale-data.js": "globalThis.PATCHWORK_BUDGET_SCALE = "
        + json_line(browser)
        + ";\n",
    }
    for filename, value in files.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != value.encode():
                parser.exit(1, f"Scaled budget study artifact differs: {path}\n")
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
    print(json_line(dict(paired=report["scores"]["paired"], replay=report["replay_selection"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
