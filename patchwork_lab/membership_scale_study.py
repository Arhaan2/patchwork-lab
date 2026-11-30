"""Score three frozen retention-export locators on 3,000 unseen layouts."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import batched
from pathlib import Path

from . import group_choice_study as group
from . import membership_study as pilot
from . import scale_study as scale
from .budget_study import LOCATOR_DIGEST
from .corpus import json_line
from .localization_study import repair_checkpoints

FORMAT = "patchwork-membership-scale-v1"
TEST = range(14000, 17000)
COMPARISONS = (("guided", "guarded"), ("halving", "guarded"), ("guided", "halving"))


def failure(case, repairs):
    for name in pilot.LOCATORS:
        arm = case["locators"][name]
        if not arm["located"] or arm["remaining"] != 1 or arm["checks"] > pilot.GROUP_BUDGET:
            return dict(phase="location", locator=name, agent=None, member=None)
        if violation := case["bound"][name].get("failure"):
            return dict(phase="bound", locator=name, agent=None, member=None, **violation)
        for agent in scale.AGENTS:
            for member in repairs[name][agent]["members"]:
                if not member["success"] or member["sibling_regressions"]:
                    return dict(phase="repair", locator=name, agent=agent, member=member["member"])
    return None


def evaluate(seed, models, checkpoint):
    case, locations, repairs = pilot.evaluate_pair(
        seed, models, checkpoint, record_bound_failure=True
    )
    case["failure"] = failure(case, repairs)
    return case, locations, repairs


def evaluate_chunk(seeds, models, checkpoint):
    before = scale.digest([models, checkpoint])
    cases = [evaluate(seed, models, checkpoint)[0] for seed in seeds]
    if scale.digest([models, checkpoint]) != before:
        raise ValueError("A policy changed during the evaluation.")
    return cases


def counts(case):
    return {name: case["locators"][name]["checks"] for name in pilot.LOCATORS}


def select(cases):
    """Look for a failure across the entire run before choosing any cost difference."""
    first_failure = next(
        (dict(seed=c["seed"], **c["failure"]) for c in cases if c["failure"]), None
    )
    first_difference = next(
        (dict(seed=c["seed"], counts=counts(c)) for c in cases if len(set(counts(c).values())) > 1),
        None,
    )
    return first_failure, first_difference


def summarize_bound(cases, arm):
    histogram = Counter()
    failures = 0
    for case in cases:
        cert = case["bound"][arm]
        histogram.update(cert["depth_histogram"])
        failures += "failure" in cert
    return dict(
        layouts=len(cases),
        exports_verified=sum(histogram.values()),
        depth_histogram=dict(histogram),
        min_checks=min(map(int, histogram), default=None),
        max_checks=max(map(int, histogram), default=None),
        failed_layouts=failures,
    )


def compare(models, checkpoint, seeds=TEST, *, workers=1):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Use distinct ascending seeds from the fresh 3,000-layout window.")
    if workers < 1:
        raise ValueError("Use one or more workers.")
    if workers == 1:
        cases = evaluate_chunk(seeds, models, checkpoint)
    else:
        # Only compact rows cross process boundaries, in predeclared seed order.
        with ProcessPoolExecutor(max_workers=workers) as pool:
            jobs = [
                pool.submit(evaluate_chunk, chunk, models, checkpoint)
                for chunk in batched(seeds, 32)
            ]
            cases = [case for job in jobs for case in job.result()]
    first_failure, first_difference = select(cases)
    featured = first_failure or first_difference
    replay = None
    if featured is not None:
        seed = featured["seed"]
        case, locations, repairs = evaluate(seed, models, checkpoint)
        if case != cases[seeds.index(seed)]:
            raise ValueError("The selected layout did not reproduce its scored result.")
        replay = pilot.capture(case, locations, repairs, checkpoint)
        costs = counts(case)
        replay.update(
            selection="first_failure" if first_failure else "first_count_difference",
            failure=first_failure,
            counts=costs,
            focus_check=None if first_failure else min(costs.values()),
        )
        if not locations["guided"]["located"]:
            replay["slot"] = None
        if first_failure and first_failure["phase"] == "location":
            arm = first_failure["locator"]
            replay["locators"][arm]["selection_result"] = locations[arm]["selection"]
    paired = {f"{a}_vs_{b}": pilot.paired_costs(cases, a, b) for a, b in COMPARISONS}
    return dict(
        layouts=len(cases),
        manifest_sha256=scale.digest(list(seeds)),
        locators={a: group.locator_summary(cases, a) for a in pilot.LOCATORS},
        paired=paired,
        bound={a: summarize_bound(cases, a) for a in pilot.LOCATORS},
        first_failure=first_failure,
        first_difference=first_difference,
        repeatable_savings=first_failure is None
        and paired["guided_vs_guarded"]["interval"]["lower"] > 0,
        cases=cases,
    ), replay


def artifacts(workers=1):
    checkpoint = group.fit_locator()
    if scale.digest(checkpoint) != LOCATOR_DIGEST:
        raise ValueError("The frozen locator fingerprint differs from the pilot.")
    models = repair_checkpoints()
    agents = {
        key: dict(
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for key, model in models.items()
    }
    scores, replay = compare(models, checkpoint, workers=workers)
    if scale.digest(checkpoint) != LOCATOR_DIGEST or any(
        scale.digest(models[k]) != a["checkpoint_sha256"] for k, a in agents.items()
    ):
        raise ValueError("Evaluation changed a frozen policy.")
    report = dict(
        format=FORMAT,
        generator_version=pilot.GROUP_CHOICE_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            group_budget=pilot.GROUP_BUDGET,
            repair_budget=pilot.BUDGET,
            exports_per_layout=pilot.EXPORTS,
            members=list(pilot.MEMBERS),
            primary_comparison="guided_vs_guarded",
            selection_order=(
                "Earliest failed layout, else earliest unequal check counts across any arms. "
                "Ties in failures use guided, guarded, halving, then frozen, "
                "scale-trained and A, B."
            ),
        ),
        locator={**checkpoint, "checkpoint_sha256": LOCATOR_DIGEST},
        agents=agents,
        scores=scores,
    )
    browser = {
        **report,
        "scores": {k: v for k, v in scores.items() if k != "cases"},
        "replay": replay,
    }
    return report, browser


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository or output root")
    parser.add_argument("--check", action="store_true", help="reproduce and compare recorded bytes")
    parser.add_argument(
        "--metadata", type=Path, help="write runtime, elapsed time and fingerprints"
    )
    parser.add_argument("--workers", type=int, default=4, help="parallel CPU workers (default 4)")
    args = parser.parse_args(argv)
    if args.workers < 1 or (args.check and args.metadata):
        parser.error("use at least one worker; --metadata is for recording only")
    start = time.perf_counter()
    report, browser = artifacts(args.workers)
    files = {
        "benchmarks/membership-scale-v1.json": json_line(report) + "\n",
        "site/membership-scale-data.js": "globalThis.PATCHWORK_MEMBERSHIP_SCALE = "
        + json_line(browser)
        + ";\n",
    }
    for filename, body in files.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != body.encode():
                parser.exit(1, f"Scaled membership artifact differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.encode())
    if args.metadata:
        args.metadata.write_text(
            json.dumps(
                dict(
                    format=FORMAT,
                    python=platform.python_version(),
                    os=platform.system(),
                    machine=platform.machine(),
                    device="CPU",
                    workers=args.workers,
                    elapsed_seconds=round(time.perf_counter() - start, 3),
                    artifact_sha256={
                        k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    scores = report["scores"]
    print(
        json_line(
            dict(
                paired=scores["paired"]["guided_vs_guarded"],
                first_failure=scores["first_failure"],
                first_difference=scores["first_difference"],
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
