"""Fit clue reliability on synthetic batches and evaluate group choice against halving."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

from . import localization_study as previous
from . import revision_learning as paired
from . import scale_study as scale
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .group_choice_env import GROUP_CHOICE_VERSION, GroupChoiceEnv
from .localization_env import EXPORTS, GROUP_BUDGET

FORMAT = "patchwork-group-choice-study-v1"
TRAIN = range(7000, 7064)
TEST = range(8000, 8064)
LOCATORS = ("trained", "halving")
SUPPORTED_LOCATORS = (*LOCATORS, "clue_blind", "budget_aware")
SIGNALS = ("revision", "schedule")
MISS_COST = 10


def fit_locator(seeds=TRAIN, env_type=GroupChoiceEnv):
    seeds = tuple(seeds)
    if not seeds or len(set(seeds)) != len(seeds) or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct, designated training layouts to fit the locator.")
    counts = {kind: {"batches": 0, "hits": 0} for kind in SIGNALS}
    neutral = 0
    for seed in seeds:
        env = env_type()
        batch, _ = env.reset(seed, member=MEMBERS[0])
        kind = batch["data"]["clue"]["signal"]
        if kind == "none":
            neutral += 1
            continue
        result = previous.transition(env, {"type": "check_group", "group": kind})
        if result["observation"]["event"] != "group_check":
            raise ValueError("The signaled cohort could not be checked on a training batch.")
        counts[kind]["batches"] += 1
        counts[kind]["hits"] += result["observation"]["data"]["failed"]
    return dict(
        format="patchwork-group-choice-locator-v1",
        groups=counts,
        neutral_batches=neutral,
        training=dict(
            layouts=len(seeds),
            manifest_sha256=scale.digest(list(seeds)),
            seed_range=[min(seeds), max(seeds)],
        ),
        prior_hits=1,
        prior_misses=1,
        miss_cost=MISS_COST,
    )


def export_weights(batch, checkpoint, *, mask_clue=False):
    """Integer weights with equal mass per ID inside and outside the flagged cohort."""
    ids = batch["exports"]
    signal = batch["clue"]["signal"]
    if mask_clue or signal == "none":
        return dict.fromkeys(ids, 1)
    cohort = set(batch["cohorts"][signal])
    stats = checkpoint["groups"][signal]
    hits = stats["hits"] + checkpoint["prior_hits"]
    misses = stats["batches"] - stats["hits"] + checkpoint["prior_misses"]
    inside = hits * (len(ids) - len(cohort))
    outside = misses * len(cohort)
    return {key: inside if key in cohort else outside for key in ids}


def bisect_cost(masses, remaining):
    """Total weighted checks and missed mass under capped, manifest-order bisection."""
    if len(masses) == 1:
        return 0, 0
    total = sum(masses)
    if not remaining:
        return 0, total - max(masses)
    mid = len(masses) // 2
    left_cost, left_miss = bisect_cost(masses[:mid], remaining - 1)
    right_cost, right_miss = bisect_cost(masses[mid:], remaining - 1)
    return total + left_cost + right_cost, left_miss + right_miss


def evaluate_options(state, cohorts, weights, budget, penalty):
    candidates = state["candidates"]
    mass = sum(weights[c] for c in candidates)
    options = {}
    for item in state["options"]:
        group = item["group"]
        tested = (
            candidates[: len(candidates) // 2]
            if group == "half"
            else [c for c in candidates if c in cohorts[group]]
        )
        if len(tested) != item["count"]:
            raise ValueError("Computed membership disagrees with the public menu.")
        tested_set = set(tested)
        complement = [c for c in candidates if c not in tested_set]
        tested_cost, tested_miss = bisect_cost([weights[c] for c in tested], budget - 1)
        other_cost, other_miss = bisect_cost([weights[c] for c in complement], budget - 1)
        checks = mass + tested_cost + other_cost
        missed = tested_miss + other_miss
        options[group] = dict(
            tested=tested,
            label=item["label"],
            loss_numerator=checks + penalty * missed,
            mass=mass,
            expected_checks_numerator=checks,
            missed_mass=missed,
        )
    return options


def budget_guard(ranked_groups, options, candidate_count, checks_left):
    """Choose the best ranked group whose two outcomes can still be bisected to one ID."""
    capacity = 1 << (checks_left - 1)

    def branches(group):
        option = options[group]
        count = len(option["tested"])
        return dict(
            group=group, label=option["label"], if_failed=count, if_healthy=candidate_count - count
        )

    preferred = branches(ranked_groups[0])
    for group in ranked_groups:
        chosen = branches(group)
        if max(chosen["if_failed"], chosen["if_healthy"]) <= capacity:
            return dict(
                checks_left=checks_left,
                capacity=capacity,
                preferred=preferred,
                chosen=chosen,
                rejected=group != preferred["group"],
            )
    raise ValueError("No offered group can resolve both outcomes within the remaining budget.")


def choose_group(state, cohorts, weights, remaining, penalty, name):
    """Rank the public menu used by the original locator policies."""
    if name not in SUPPORTED_LOCATORS:
        raise ValueError("Unknown locator.")
    options = evaluate_options(state, cohorts, weights, remaining, penalty)
    if name == "halving":
        return options, "half", None
    # Deterministic ties favor halving and then a stable group name.
    ranked = sorted(options, key=lambda g: (options[g]["loss_numerator"], g != "half", g))
    if name == "budget_aware":
        guard = budget_guard(ranked, options, len(state["candidates"]), remaining)
        return options, guard["chosen"]["group"], guard
    return options, ranked[0], None


def locate(env, opening, checkpoint, name):
    if name not in SUPPORTED_LOCATORS:
        raise ValueError("Unknown locator.")
    batch = opening["data"]
    cohorts = {kind: set(ids) for kind, ids in batch["cohorts"].items()}
    weights = export_weights(batch, checkpoint, mask_clue=name == "clue_blind")
    view = opening
    checks = []
    while view["remaining"] and len(view["data"]["candidates"]) > 1:
        state = view["data"]
        options, group, guard = choose_group(
            state, cohorts, weights, view["remaining"], checkpoint["miss_cost"], name
        )
        choice = options[group]
        step = previous.transition(env, {"type": "check_group", "group": group})
        view = step["observation"]
        if view["event"] != "group_check" or step["terminated"] or step["truncated"]:
            raise ValueError("A legal group check did not return a group result.")
        checks.append(
            dict(
                **step,
                **({"guard": guard} if guard is not None else {}),
                before=state["candidates"],
                tested=choice["tested"],
                retained=view["data"]["candidates"],
                clue=batch["clue"],
                options=state["options"],
                label=choice["label"],
                estimates={
                    g: {k: v for k, v in opt.items() if k not in ("tested", "label")}
                    for g, opt in options.items()
                },
            )
        )
    survivors = view["data"]["candidates"]
    component = max(survivors, key=weights.__getitem__)
    selected = previous.transition(env, {"type": "select_export", "component": component})
    return dict(
        initial=opening,
        checks=checks,
        selection=selected,
        located=selected["observation"]["event"] == "report",
        export=component,
        remaining=survivors,
    )


def first_difference(left, right):
    if left["initial"] != right["initial"]:
        raise ValueError("Both locators must start from the same public observation.")
    for n, (a, b) in enumerate(zip(left["checks"], right["checks"], strict=False), 1):
        if a["before"] != b["before"] or a["clue"] != b["clue"] or a["options"] != b["options"]:
            raise ValueError("Identical choice prefixes reached different public states.")
        if set(a["tested"]) != set(b["tested"]):
            return dict(check=n, clue=a["clue"], before=a["before"], options=a["options"])
        if a["observation"] != b["observation"]:
            raise ValueError("Identical tested groups returned different evidence.")
    if len(left["checks"]) != len(right["checks"]):
        raise ValueError("Identical choices terminated at different checks.")
    return None


def repair_pair(seed, model, location, *, env_type=GroupChoiceEnv):
    members = [
        previous.run_member(seed, m, model["policy"], location, env_type=env_type) for m in MEMBERS
    ]
    return dict(
        seed=seed,
        members=members,
        divergence=paired.divergences(members) if location["located"] else None,
    )


def repair_scores(pair):
    members = pair["members"]
    opened = [m for m in members if m["localized"]]
    return dict(
        episodes=len(members),
        started=len(opened),
        verified=sum(m["success"] for m in members),
        pairs=int(all(m["success"] for m in members)),
        checks=sum(m["trace"][-1]["observation"]["data"]["checks"] for m in opened),
        regressions=sum(m["sibling_regressions"] for m in opened),
    )


def locator_summary(cases, name):
    rows = [c["locators"][name] for c in cases]
    counts = Counter(r["checks"] for r in rows)
    checks = sum(r["checks"] for r in rows)
    repairs = {}
    for agent in scale.AGENTS:
        repairs[agent] = {
            k: sum(r["repairs"][agent][k] for r in rows) for k in rows[0]["repairs"][agent]
        }
    return dict(
        layouts=len(rows),
        located=sum(r["located"] for r in rows),
        checks=checks,
        mean_checks=checks / len(rows),
        histogram={str(k): counts[k] for k in sorted(counts)},
        unresolved_selections=sum(r["remaining"] > 1 for r in rows),
        repairs=repairs,
    )


def compare(models, checkpoint, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Evaluate distinct held-out layouts in ascending order.")
    cases, featured, earliest, first_miss = [], None, None, None
    costs = dict.fromkeys(("fewer", "equal", "more"), 0)
    for seed in seeds:
        locations = {}
        for name in (*LOCATORS, "clue_blind"):
            env = GroupChoiceEnv()
            opening, _ = env.reset(seed, member=MEMBERS[0])
            locations[name] = locate(env, opening, checkpoint, name)
        trained, halving, blind = (locations[n] for n in (*LOCATORS, "clue_blind"))
        difference = first_difference(trained, halving)
        change = len(trained["checks"]) - len(halving["checks"])
        costs["fewer" if change < 0 else "more" if change > 0 else "equal"] += 1
        signal = opening["data"]["clue"]["signal"]
        if not halving["located"] or len(halving["remaining"]) != 1:
            raise ValueError("Halving failed its one-export solvability control.")
        relation = (
            "neutral"
            if signal == "none"
            else (
                "relevant"
                if halving["export"] in opening["data"]["cohorts"][signal]
                else "incidental"
            )
        )
        case = dict(
            seed=seed,
            signal=signal,
            clue_outcome=relation,
            locators={},
            first_divergent_check=difference["check"] if difference else None,
            clue_blind=dict(located=blind["located"], checks=len(blind["checks"])),
        )
        for name in LOCATORS:
            run = locations[name]
            row = dict(
                located=run["located"],
                checks=len(run["checks"]),
                remaining=len(run["remaining"]),
                repairs={},
                groups=[s["action"]["group"] for s in run["checks"]],
            )
            case["locators"][name] = row
            run["agents"] = {}
            for agent, model in models.items():
                pair = repair_pair(seed, model, run)
                run["agents"][agent] = pair
                row["repairs"][agent] = repair_scores(pair)
        paths = {n: locations[n] for n in LOCATORS}
        if featured is None or (difference and earliest is None):
            featured = dict(
                seed=seed,
                selection="first_divergence" if difference else "no_divergence",
                divergence=difference,
                locators=paths,
            )
        if first_miss is None:
            missed = next((n for n in LOCATORS if not locations[n]["located"]), None)
            if missed:
                first_miss = dict(
                    seed=seed,
                    selection="first_localization_failure",
                    failed_locator=missed,
                    divergence=difference,
                    locators=paths,
                )
        if difference and earliest is None:
            earliest = {"seed": seed, "check": difference["check"]}
        cases.append(case)
    clue_groups = {}
    for outcome in ("relevant", "incidental", "neutral"):
        subset = [c for c in cases if c["clue_outcome"] == outcome]
        clue_groups[outcome] = dict(
            layouts=len(subset),
            locators={
                name: dict(
                    checks=sum(c["locators"][name]["checks"] for c in subset),
                    located=sum(c["locators"][name]["located"] for c in subset),
                )
                for name in LOCATORS
            },
        )
    scores = dict(
        layouts=len(seeds),
        locators={n: locator_summary(cases, n) for n in LOCATORS},
        cost_comparison=costs,
        clue_outcomes=clue_groups,
        clue_blind=dict(
            layouts=len(cases),
            checks=sum(c["clue_blind"]["checks"] for c in cases),
            located=sum(c["clue_blind"]["located"] for c in cases),
        ),
        divergent_layouts=sum(c["first_divergent_check"] is not None for c in cases),
        first_divergence=earliest,
        first_miss=(
            {"seed": first_miss["seed"], "locator": first_miss["failed_locator"]}
            if first_miss
            else None
        ),
        cases=cases,
        manifest_sha256=scale.digest(list(seeds)),
    )
    return scores, featured, first_miss


def artifacts():
    models = previous.repair_checkpoints()
    checkpoint = fit_locator()
    policy_hash = scale.digest(checkpoint)
    agents = {
        n: dict(
            checkpoint_sha256=scale.digest(m),
            training_layouts=m["training"]["layouts"],
            training_episodes=m["training"]["episodes"],
        )
        for n, m in models.items()
    }
    scores, replay, first_miss = compare(models, checkpoint)
    if policy_hash != scale.digest(checkpoint) or any(
        agents[n]["checkpoint_sha256"] != scale.digest(m) for n, m in models.items()
    ):
        raise ValueError("Evaluation mutated a frozen policy.")
    report = dict(
        format=FORMAT,
        generator_version=GROUP_CHOICE_VERSION,
        config=dict(
            training_seed_range=[TRAIN.start, TRAIN.stop - 1],
            test_seed_range=[TEST.start, TEST.stop - 1],
            train_layouts=len(TRAIN),
            test_layouts=len(TEST),
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            miss_cost=MISS_COST,
            selection_order="Ascending layout seed, then first check with different tested IDs.",
        ),
        agents=agents,
        locator={**checkpoint, "checkpoint_sha256": policy_hash},
        scores=scores,
        replay_selection=dict(
            seed=replay["seed"],
            selection=replay["selection"],
            first_divergence=scores["first_divergence"],
        ),
    )
    return report, {**report, "replay": replay, "failure_replay": first_miss}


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
        "benchmarks/group-choice-v1.json": json.dumps(report, indent=2) + "\n",
        "site/group-choice-data.js": "globalThis.PATCHWORK_GROUP_CHOICE = "
        + json_line(browser)
        + ";\n",
    }
    for filename, output in files.items():
        path, body = args.root / filename, output.encode()
        if args.check:
            if not path.is_file() or path.read_bytes() != body:
                parser.exit(1, f"Group-choice artifact differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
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
                        name: hashlib.sha256(value.encode()).hexdigest()
                        for name, value in files.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    print(
        json_line(
            dict(
                located={
                    n: scores["located"] for n, scores in report["scores"]["locators"].items()
                },
                costs=report["scores"]["cost_comparison"],
                replay=report["replay_selection"],
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
