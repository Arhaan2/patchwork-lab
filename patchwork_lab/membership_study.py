"""Evaluate clue-guided assignment to a fixed halving tree on 64 fresh retention pairs."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

from . import budget_scale_study as earlier
from . import budget_study as pilot
from . import group_choice_study as group
from . import localization_study as previous
from . import membership_policy as membership
from . import scale_study as scale
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .group_choice_env import GROUP_CHOICE_VERSION, GroupChoiceEnv, group_options, offered_groups
from .localization_env import EXPORTS, GROUP_BUDGET
from .paired_stats import summarize_checks

FORMAT = "patchwork-membership-study-v1"
TEST = range(13000, 13064)
LOCATORS = ("guided", "guarded", "halving")
COMPARISONS = (("guided", "guarded"), ("guided", "halving"), ("guarded", "halving"))


class BoundViolation(ValueError):
    """A public outcome prefix that cannot certify the remaining candidates."""

    def __init__(self, message, answers, ids, remaining):
        super().__init__(message)
        self.witness = dict(
            previous_answers=list(answers), candidates=ids, checks_remaining=remaining
        )


def verify_tree(name, opening, checkpoint, run, *, assigned_order=None):
    """Explore both truthful answers at every public check. One leaf per target ID."""
    batch = opening["data"]
    manifest = batch["exports"]
    budget = opening["remaining"]
    cohorts = {g: set(ids) for g, ids in batch["cohorts"].items()}
    weights = group.export_weights(batch, checkpoint)
    order = assigned_order
    if name == "guided" and order is None:
        order = membership.ordered_exports(batch, checkpoint)
    if order is not None and (len(order) != len(manifest) or set(order) != set(manifest)):
        raise ValueError("Assigned tree slots must cover the manifest exactly once.")
    leaves = {}

    def visit(ids, depth, observed, answers):
        if len(ids) == 1:
            target = ids[0]
            if target in leaves:
                raise ValueError("One possible failing export appears in two leaves.")
            leaves[target] = depth
            if observed and (
                ids != run["remaining"] or target != run["export"] or depth != len(run["checks"])
            ):
                raise ValueError("The recorded selection differs from its counterfactual leaf.")
            return
        remaining = budget - depth
        if remaining <= 0:
            raise BoundViolation(
                "Some possible targets cannot be isolated within the check budget.",
                answers,
                ids,
                remaining,
            )
        if name == "guided":
            assigned = membership.chosen_half(order, ids)
            tested = set(assigned)
            if len(assigned) != len(tested) or len(tested) != len(ids) // 2:
                raise BoundViolation(
                    "The guided policy must submit a half with distinct export IDs.",
                    answers,
                    ids,
                    remaining,
                )
        else:
            offered = offered_groups(ids, cohorts)
            state = dict(candidates=ids, options=group_options(offered))
            mode = "budget_aware" if name == "guarded" else "halving"
            try:
                _, chosen, _ = group.choose_group(
                    state, cohorts, weights, remaining, checkpoint["miss_cost"], mode
                )
            except ValueError as exc:
                raise BoundViolation(str(exc), answers, ids, remaining) from exc
            tested = offered[chosen]
        inside = [i for i in ids if i in tested]
        outside = [i for i in ids if i not in tested]
        if not inside or not outside or len(inside) != len(tested):
            raise BoundViolation("A check leaves an invalid branch.", answers, ids, remaining)
        if max(len(inside), len(outside)) > 2 ** (remaining - 1):
            failed = len(inside) >= len(outside)
            raise BoundViolation(
                "A check leaves an oversized branch.",
                (*answers, failed),
                inside if failed else outside,
                remaining - 1,
            )
        failed = False
        if observed:
            step = run["checks"][depth]
            failed = step["observation"]["data"]["failed"]
            if (
                step["before"] != ids
                or set(step["tested"]) != tested
                or step["retained"] != (inside if failed else outside)
            ):
                raise ValueError("The exhaustive tree disagrees with the real search.")
        visit(inside, depth + 1, observed and failed, (*answers, True))
        visit(outside, depth + 1, observed and not failed, (*answers, False))

    if len(manifest) != len(set(manifest)):
        raise ValueError("The public manifest contains duplicate export IDs.")
    visit(manifest, 0, run is not None, ())
    if set(leaves) != set(manifest):
        raise ValueError("The verified leaves do not cover the public manifest.")
    counts = Counter(leaves.values())
    return dict(
        exports_verified=len(leaves),
        min_checks=min(counts),
        max_checks=max(counts),
        depth_histogram={str(k): count for k, count in sorted(counts.items())},
        export_depths_sha256=scale.digest([(key, leaves[key]) for key in manifest]),
    )


def bound_summary(cases, name):
    histogram = Counter()
    for case in cases:
        histogram.update(case["bound"][name]["depth_histogram"])
    return dict(
        layouts=len(cases),
        exports_verified=sum(histogram.values()),
        min_checks=min(map(int, histogram)),
        max_checks=max(map(int, histogram)),
        depth_histogram=dict(histogram),
    )


def paired_costs(cases, contender, baseline):
    scores = summarize_checks(
        (c["locators"][contender]["checks"], c["locators"][baseline]["checks"]) for c in cases
    )
    return dict(
        contender=contender,
        baseline=baseline,
        contender_checks=scores.pop("guarded_checks"),
        baseline_checks=scores.pop("halving_checks"),
        **scores,
    )


def evaluate_pair(seed, models, checkpoint, *, record_bound_failure=False):
    case = dict(seed=seed, bound={}, locators={})
    locations, repairs = {}, {}
    for name in LOCATORS:
        env = GroupChoiceEnv()
        opening, _ = env.reset(seed, member=MEMBERS[0])
        if locations and opening != locations["guided"]["initial"]:
            raise ValueError("Locators received different public batches.")
        if name == "guided":
            run = membership.locate(env, opening, checkpoint)
        else:
            mode = "budget_aware" if name == "guarded" else "halving"
            run = group.locate(env, opening, checkpoint, mode)
        observed = run
        if record_bound_failure and (
            not run["located"]
            or len(run["remaining"]) != 1
            or len(run["checks"]) > opening["remaining"]
        ):
            # Preserve an actual missed or premature selection for the replay. Its
            # empirical repair result and the full policy tree are separate measurements.
            observed = None
        try:
            case["bound"][name] = verify_tree(name, opening, checkpoint, observed)
        except BoundViolation as exc:
            if not record_bound_failure:
                raise
            case["bound"][name] = dict(
                exports_verified=0,
                depth_histogram={},
                failure=dict(message=str(exc), witness=exc.witness),
            )
        pairs = {agent: group.repair_pair(seed, models[agent], run) for agent in scale.AGENTS}
        case["locators"][name] = dict(
            located=run["located"],
            export=run["export"],
            remaining=len(run["remaining"]),
            checks=len(run["checks"]),
            groups=[s["action"]["group"] for s in run["checks"]],
            repairs={agent: group.repair_scores(pair) for agent, pair in pairs.items()},
        )
        locations[name], repairs[name] = run, pairs
    case["signal"] = locations["guided"]["initial"]["data"]["clue"]["signal"]
    case["savings_vs_guarded"] = len(locations["guarded"]["checks"]) - len(
        locations["guided"]["checks"]
    )
    return case, locations, repairs


def slot_evidence(run, checkpoint):
    target = run["export"]
    batch = run["initial"]["data"]
    manifest = batch["exports"]
    order = membership.ordered_exports(batch, checkpoint)
    depths = membership.slot_depths(len(manifest))
    signal = batch["clue"]["signal"]
    cohort = set(batch["cohorts"].get(signal, ()))
    manifest_index, slot = manifest.index(target), order.index(target)
    shortest = min(depths)
    short = [exp for exp, depth in zip(order, depths, strict=True) if depth == shortest]
    return dict(
        export=target,
        manifest_position=manifest_index + 1,
        guided_position=slot + 1,
        manifest_depth=depths[manifest_index],
        guided_depth=depths[slot],
        short_slots=len(short),
        short_slot_exports=short,
        clue_member=target in cohort,
        weight=group.export_weights(batch, checkpoint)[target],
        cohort_count=len(cohort),
        clue_members_in_short_slots=sum(exp in cohort for exp in short),
    )


def search_views(case, locations, repairs):
    views = {}
    for name, run in locations.items():
        checks = [
            {
                **earlier.check_view(i, step),
                "tested_exports": step["tested"],
                "retained_exports": step["retained"],
            }
            for i, step in enumerate(run["checks"], 1)
        ]
        views[name] = dict(
            checks=checks,
            export=run["export"],
            located=run["located"],
            remaining=len(run["remaining"]),
            repairs=case["locators"][name]["repairs"],
            agents=repairs[name],
        )
    return views


def capture(case, locations, repairs, checkpoint):
    guided = locations["guided"]
    return dict(
        selection="first_win",
        seed=case["seed"],
        clue=guided["initial"]["data"]["clue"],
        focus_check=len(guided["checks"]),
        checks_saved=case["savings_vs_guarded"],
        slot=slot_evidence(guided, checkpoint),
        locators=search_views(case, locations, repairs),
    )


def compare(models, checkpoint, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Use ascending distinct seeds from the fresh membership pilot.")
    cases, replay = [], None
    for seed in seeds:
        case, locations, repairs = evaluate_pair(seed, models, checkpoint)
        if (
            replay is None
            and case["savings_vs_guarded"] > 0
            and all(
                r["located"]
                and all(m["pairs"] and not m["regressions"] for m in r["repairs"].values())
                for r in case["locators"].values()
            )
        ):
            replay = capture(case, locations, repairs, checkpoint)
        cases.append(case)
    scores = dict(
        layouts=len(cases),
        manifest_sha256=scale.digest(list(seeds)),
        locators={name: group.locator_summary(cases, name) for name in LOCATORS},
        paired={f"{a}_vs_{b}": paired_costs(cases, a, b) for a, b in COMPARISONS},
        bound={name: bound_summary(cases, name) for name in LOCATORS},
        first_win={k: replay[k] for k in ("seed", "focus_check", "checks_saved")}
        if replay
        else None,
        cases=cases,
    )
    return scores, replay


def artifacts():
    checkpoint = group.fit_locator()
    if scale.digest(checkpoint) != pilot.LOCATOR_DIGEST:
        raise ValueError("Clue calibration differs from its frozen pilot fingerprint.")
    models = previous.repair_checkpoints()
    agents = {
        key: dict(
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for key, model in models.items()
    }
    scores, replay = compare(models, checkpoint)
    if scale.digest(checkpoint) != pilot.LOCATOR_DIGEST or any(
        scale.digest(models[k]) != a["checkpoint_sha256"] for k, a in agents.items()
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
                "Ascending seed, first fully repaired pair using fewer guided checks than fallback."
            ),
        ),
        locator={**checkpoint, "checkpoint_sha256": pilot.LOCATOR_DIGEST},
        agents=agents,
        scores=scores,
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
    parser.add_argument("--metadata", type=Path, help="write runtime and artifact fingerprints")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a run")
    start = time.perf_counter()
    report, browser = artifacts()
    files = {
        "benchmarks/membership-v1.json": json_line(report) + "\n",
        "site/membership-data.js": "globalThis.PATCHWORK_MEMBERSHIP = "
        + json_line(browser)
        + ";\n",
    }
    for filename, body in files.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or body.encode() != path.read_bytes():
                parser.exit(1, f"Membership study artifact differs: {path}\n")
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
                first_win=report["scores"]["first_win"],
                totals={k: v["checks"] for k, v in report["scores"]["locators"].items()},
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
