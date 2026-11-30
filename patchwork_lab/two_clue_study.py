"""Compare two public batch clues with frozen one-clue halving on paired repair layouts."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from functools import partial
from pathlib import Path

from . import budget_study as budget
from . import group_choice_study as group
from . import localization_study as previous
from . import membership_policy as membership
from . import membership_study as trees
from . import scale_study as scale
from . import two_clue_policy as policy
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .localization_env import EXPORTS, GROUP_BUDGET

FORMAT = "patchwork-two-clue-study-v1"
TEST = range(18000, 18064)
LOCATORS = ("one", "two")
SECONDARY_DIGEST = "1e179582ce69a857ad76bda341eac3e72b2e11a6c6ff9f84d04fecd77e749336"


def evaluate_pair(seed, models, primary, secondary):
    """Run matched public searches and hand both native environments to each repair agent."""
    case = dict(seed=seed, locators={}, bound={})
    locations, pairs, orders = {}, {}, {}
    for arm in LOCATORS:
        env_type = partial(policy.TwoClueEnv, mask_secondary=arm == "one")
        env = env_type()
        opening, _ = env.reset(seed, member=MEMBERS[0])
        batch = opening["data"]
        if arm == "one":
            if batch["secondary_clue"]["signal"] != "none":
                raise ValueError("The one-clue control received the second report.")
            # Run the released implementation on its own public observation.
            order = membership.ordered_exports(batch, primary)
            run = membership.locate(env, opening, primary)
        else:
            control = locations["one"]["initial"]
            masked = {**batch, "secondary_clue": control["data"]["secondary_clue"]}
            if {**opening, "data": masked} != control:
                raise ValueError("Paired public openings differ outside the second report.")
            order = policy.ordered_exports(batch, primary, secondary)
            run = policy.locate(env, opening, primary, secondary)

        proof = trees.verify_tree("guided", opening, primary, run, assigned_order=order)
        if proof["depth_histogram"] != {"9": 24, "10": 976}:
            raise ValueError("The assigned tree does not have the expected 1,000 singleton leaves.")
        if not run["located"] or run["remaining"] != [run["export"]]:
            raise ValueError("The observed singleton did not open the failing export's report.")
        agent_runs = {
            name: group.repair_pair(seed, model, run, env_type=env_type)
            for name, model in models.items()
        }
        locations[arm], pairs[arm], orders[arm] = run, agent_runs, order
        case["bound"][arm] = proof
        case["locators"][arm] = dict(
            located=run["located"],
            export=run["export"],
            checks=len(run["checks"]),
            remaining=len(run["remaining"]),
            repairs={name: group.repair_scores(pair) for name, pair in agent_runs.items()},
        )

    one, two = (locations[a] for a in LOCATORS)
    if (
        one["export"] != two["export"]
        or one["selection"]["observation"] != two["selection"]["observation"]
    ):
        raise ValueError("The paired searches did not open the same synthetic failure.")
    batch = two["initial"]["data"]
    case["primary_signal"] = batch["clue"]["signal"]
    case["secondary_signal"] = batch["secondary_clue"]["signal"]
    if case["secondary_signal"] == "none":
        if orders["one"] != orders["two"] or one != two:
            raise ValueError("An absent secondary report changed the assigned tree or live path.")
        case["absent_path_agreement"] = True
    delta = len(one["checks"]) - len(two["checks"])
    case["checks_saved"] = delta
    case["change"] = {1: "promotion", -1: "demotion", 0: "unchanged"}[delta]
    return case, locations, pairs, orders


def capture(case, locations, pairs, orders, primary, secondary):
    run = locations["two"]
    target = run["export"]
    batch = run["initial"]["data"]
    depths = membership.slot_depths(len(batch["exports"]))
    shortest = min(depths)
    slot = dict(export=target, manifest_position=batch["exports"].index(target) + 1)
    for arm in LOCATORS:
        order = orders[arm]
        position = order.index(target)
        depth = depths[position]
        if depth != case["locators"][arm]["checks"]:
            raise ValueError("The assignment evidence differs from the observed check count.")
        arm_batch = locations[arm]["initial"]["data"]
        calibration = secondary if arm == "two" else None
        evidence = policy.export_evidence(arm_batch, target, primary, calibration)
        weights = policy.weights(arm_batch, primary, calibration)
        ranked = sorted(arm_batch["exports"], key=weights.__getitem__, reverse=True)
        slot[arm] = dict(
            position=position + 1,
            rank=ranked.index(target) + 1,
            depth=depth,
            short=depth == shortest,
            short_slot_exports=[
                component for component, d in zip(order, depths, strict=True) if d == shortest
            ],
            **evidence,
        )
    return dict(
        selection=f"first_{case['change']}",
        change=case["change"],
        seed=case["seed"],
        target_export=target,
        clue=batch["clue"],
        secondary_clue=batch["secondary_clue"],
        cohorts=batch["cohorts"],
        # First check where just one of the two arms has isolated the failing export.
        focus_check=min(slot[arm]["depth"] for arm in LOCATORS),
        checks_saved=case["checks_saved"],
        slot=slot,
        bound=case["bound"],
        locators=trees.search_views(case, locations, pairs),
    )


def compare(models, primary, secondary, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Evaluate distinct fresh two-clue pilot seeds in ascending order.")
    cases, replay = [], None
    for seed in seeds:
        case, runs, repairs, orders = evaluate_pair(seed, models, primary, secondary)
        if replay is None and case["change"] != "unchanged":
            replay = capture(case, runs, repairs, orders, primary, secondary)
        cases.append(case)
    paired = trees.paired_costs(cases, "two", "one")
    promotions = sum(c["change"] == "promotion" for c in cases)
    demotions = sum(c["change"] == "demotion" for c in cases)
    if paired["total_saved"] != promotions - demotions:
        raise ValueError("Changed nine-check assignments do not explain the paired check savings.")
    absent = sum(c["secondary_signal"] == "none" for c in cases)
    scores = dict(
        layouts=len(cases),
        manifest_sha256=scale.digest(list(seeds)),
        locators={arm: group.locator_summary(cases, arm) for arm in LOCATORS},
        bound={arm: trees.bound_summary(cases, arm) for arm in LOCATORS},
        paired=paired,
        movements=dict(
            promotions=promotions,
            demotions=demotions,
            unchanged=len(cases) - promotions - demotions,
            secondary_present=len(cases) - absent,
            secondary_absent=absent,
            absent_path_agreements=sum(c.get("absent_path_agreement", False) for c in cases),
        ),
        first_change={k: replay[k] for k in ("seed", "change", "focus_check", "checks_saved")}
        if replay
        else None,
        cases=cases,
    )
    return scores, replay


def artifacts():
    primary = group.fit_locator()
    if scale.digest(primary) != budget.LOCATOR_DIGEST:
        raise ValueError("The primary clue calibration changed since the frozen one-clue study.")
    secondary = policy.fit_secondary()
    secondary_hash = scale.digest(secondary)
    if secondary_hash != SECONDARY_DIGEST:
        raise ValueError("The secondary calibration differs from its frozen training fingerprint.")
    models = previous.repair_checkpoints()
    agents = {
        name: dict(
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for name, model in models.items()
    }
    scores, replay = compare(models, primary, secondary)
    if (
        scale.digest(primary) != budget.LOCATOR_DIGEST
        or scale.digest(secondary) != secondary_hash
        or any(scale.digest(models[k]) != a["checkpoint_sha256"] for k, a in agents.items())
    ):
        raise ValueError("Evaluation changed a frozen locator or repair agent.")
    report = dict(
        format=FORMAT,
        generator_version=policy.TWO_CLUE_VERSION,
        config=dict(
            training_seed_range=[policy.TRAIN.start, policy.TRAIN.stop - 1],
            test_seed_range=[TEST.start, TEST.stop - 1],
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            members=list(MEMBERS),
            selection_order="First ascending seed where the failing export changes depth.",
        ),
        agents=agents,
        locator={**primary, "checkpoint_sha256": budget.LOCATOR_DIGEST},
        secondary_locator={**secondary, "checkpoint_sha256": secondary_hash},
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
    parser.add_argument("--check", action="store_true", help="reproduce and compare artifact bytes")
    parser.add_argument("--metadata", type=Path, help="record runtime and artifact fingerprints")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a run")
    start = time.perf_counter()
    report, browser = artifacts()
    files = {
        "benchmarks/two-clue-v1.json": json_line(report) + "\n",
        "site/two-clue-data.js": "globalThis.PATCHWORK_TWO_CLUE = " + json_line(browser) + ";\n",
    }
    for filename, output in files.items():
        path, body = args.root / filename, output.encode()
        if args.check:
            if not path.is_file() or path.read_bytes() != body:
                parser.exit(1, f"Two-clue study artifact differs: {path}\n")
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
                        k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    print(json_line({k: report["scores"][k] for k in ("first_change", "movements", "paired")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
