"""Run a shared group-check locator and two frozen retention-repair policies on CPU."""

from __future__ import annotations

import argparse
import json
import platform
import time
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

from . import consumer_learning as consumer
from . import revision_learning as paired
from . import scale_study as scale
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .localization_env import EXPORTS, GROUP_BUDGET, LOCALIZATION_VERSION, LocalizationEnv

FORMAT = "patchwork-localization-study-v1"
TRAIN = range(5000, 5064)
TEST = range(4000, 4064)
BRANCHES = ("tested", "complement")
# Published by the previous 3,000-layout study, including training and settings.
FRESH_DIGEST = "7e6d9a239253197ff46fbb09f5a505b321347a251d7eab6d55e720db71f41836"


def transition(env, action):
    obs, reward, terminated, truncated, info = env.step(action)
    return dict(
        action=action,
        observation=obs,
        reward=reward,
        terminated=terminated,
        truncated=truncated,
        info=info,
    )


def locate(env, initial, policy):
    """Use only the manifest and check results to choose an export, without repair feedback."""
    exports = initial["data"]["exports"]
    lo, hi = 0, len(exports)
    checks = []
    while hi - lo > 1:
        mid = (lo + hi) // 2
        step = transition(env, {"type": "check_group", "start": lo, "stop": mid})
        if step["observation"]["event"] != "group_check" or step["terminated"] or step["truncated"]:
            raise ValueError("A balanced locator exceeded the group-check budget.")
        failed = step["observation"]["data"]["failed"]
        retained = policy["fail" if failed else "pass"]
        next_lo, next_hi = (lo, mid) if retained == "tested" else (mid, hi)
        checks.append(
            dict(
                **step,
                before=hi - lo,
                tested=mid - lo,
                after=next_hi - next_lo,
                before_range=[lo, hi],
                after_range=[next_lo, next_hi],
                failures=int(failed),
                retained=retained,
            )
        )
        lo, hi = next_lo, next_hi
    selected = transition(env, {"type": "select_export", "component": exports[lo]})
    return dict(
        initial=initial,
        checks=checks,
        export=exports[lo],
        remaining=hi - lo,
        selection=selected,
        located=selected["observation"]["event"] == "report",
    )


def localization_failure(decisions):
    # Diagnose the first discarded positive interval after the submitted export missed.
    first = next(
        (
            n
            for n, c in enumerate(decisions["checks"], 1)
            if (c["retained"] == "tested") != bool(c["failures"])
        ),
        None,
    )
    return dict(phase="localization", reason="selected a healthy export", check=first)


def fit_locator(seeds=TRAIN, env_type=LocalizationEnv):
    """Fit the four possible two-row policies by their terminal selection rewards."""
    seeds = tuple(seeds)
    if not seeds or len(set(seeds)) != len(seeds) or not set(seeds).issubset(TRAIN):
        raise ValueError("Locator fitting requires distinct training layouts.")
    trials, first_miss = [], None
    for passed, failed in product(BRANCHES, repeat=2):
        policy = {"pass": passed, "fail": failed}
        reward = 0
        for seed in seeds:
            env = env_type()
            opening, _ = env.reset(seed, member=MEMBERS[0])
            decisions = locate(env, opening, policy)
            reward += decisions["selection"]["reward"]
            if not decisions["located"] and first_miss is None:
                first_miss = dict(
                    seed=seed,
                    member=MEMBERS[0],
                    phase="training",
                    selection="first_training_failure",
                    policy=policy,
                    first_failure=dict(
                        seed=seed,
                        member=MEMBERS[0],
                        agent="locator",
                        **localization_failure(decisions),
                    ),
                    localization=decisions,
                    agents={},
                )
        trials.append(dict(policy=policy, terminal_reward=reward, episodes=len(seeds)))
    winner = max(trials, key=lambda row: row["terminal_reward"])
    checkpoint = dict(
        format="patchwork-locator-policy-v1",
        policy=winner["policy"],
        trials=trials,
        training=dict(
            layouts=len(seeds),
            episodes=len(seeds) * len(trials),
            first_seed=min(seeds),
            last_seed=max(seeds),
            manifest_sha256=scale.digest(list(seeds)),
        ),
    )
    return checkpoint, first_miss


def repair_checkpoints():
    models = {"frozen": scale.released_checkpoint(), "fresh": scale.train()[0]}
    expected = {"frozen": scale.RELEASE_DIGEST, "fresh": FRESH_DIGEST}
    if any(scale.digest(model) != expected[name] for name, model in models.items()):
        raise ValueError("Repair checkpoint differs from its published scale-study fingerprint.")
    return models


def handoff(seed, member, decisions, *, env_type=LocalizationEnv):
    """Drive another actual environment through the saved locator actions before repair."""
    env = env_type()
    opening, _ = env.reset(seed, member=member)
    if opening != decisions["initial"]:
        raise ValueError("The paired batch changed across locator runs.")
    for logged in [*decisions["checks"], decisions["selection"]]:
        actual = transition(env, logged["action"])
        if any(value != logged[key] for key, value in actual.items()):
            raise ValueError(
                "A recorded locator action did not reproduce across agents or members."
            )
    return env, actual["observation"]


def run_member(seed, member, table, decisions, *, env_type=LocalizationEnv):
    env, result = handoff(seed, member, decisions, env_type=env_type)
    if not decisions["located"]:
        return dict(seed=seed, member=member, localized=False, success=False, trace=[])
    investigator = consumer.Investigator(table, "trained")
    return {
        "localized": True,
        **paired.rollout(env, investigator, seed, member, True, initial=result),
    }


def failure_reason(member, decisions):
    if not member["localized"]:
        return localization_failure(decisions)
    stage = scale.mistake(
        {**member, "fanouts": [len(t["decision"]["candidates"]) for t in member["trace"][:-1]]}
    )
    return dict(phase="repair", **stage)


def compare(models, policy, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or not set(seeds).issubset(TEST):
        raise ValueError("Evaluation requires distinct held-out layouts in ascending order.")
    hist = Counter()
    matches = dict.fromkeys(("both", "frozen_only", "fresh_only", "neither"), 0)
    totals = dict.fromkeys(
        (
            "episodes",
            "localized_episodes",
            "repair_success_given_localized",
            "end_to_end_repairs",
            "both_repaired",
            "known_export_repairs",
            "known_export_pairs",
            "sibling_regressions",
            "behavioral_checks",
            "failed_checks",
            "consumers_checked",
            "correct_route",
            "correct_scope",
            "correct_edit",
        ),
        0,
    )
    policies = {name: totals.copy() for name in scale.AGENTS}
    cases, featured, first_failure = [], None, None
    for seed in seeds:
        env = LocalizationEnv()
        initial, _ = env.reset(seed, member=MEMBERS[0])
        decisions = locate(env, initial, policy)
        hist[len(decisions["checks"])] += 1
        pair = {}
        flags = {}
        case = dict(
            seed=seed,
            located=decisions["located"],
            checks=len(decisions["checks"]),
            locator_trace_sha256=scale.digest(decisions),
            agents={},
        )
        for name in scale.AGENTS:
            stats = policies[name]
            table = models[name]["policy"]
            members, controls = [], []
            for member in MEMBERS:
                row = run_member(seed, member, table, decisions)
                members.append(row)
                # This independent control starts with the named export. It never
                # hands its observation to either the locator or the gated run.
                control = scale.run_episode(seed, member, table, trace=True)
                controls.append(control["success"])
                stats["episodes"] += 1
                stats["localized_episodes"] += row["localized"]
                stats["end_to_end_repairs"] += row["success"]
                stats["known_export_repairs"] += control["success"]
                if row["localized"]:
                    if [t["action"] for t in control["trace"]] != [
                        t["action"] for t in row["trace"]
                    ] or row["success"] != control["success"]:
                        raise ValueError("The gated repair differs from its named-export control.")
                    grade = row["trace"][-1]["observation"]["data"]
                    stats["behavioral_checks"] += grade["checks"]
                    stats["failed_checks"] += grade["failures"]
                    stats["consumers_checked"] += row["consumers_checked"]
                    stats["sibling_regressions"] += row["sibling_regressions"]
                    stats["correct_route"] += row["route_correct"]
                    stats["correct_scope"] += row["owner_correct"]
                    stats["correct_edit"] += row["edit_correct"]
                    stats["repair_success_given_localized"] += row["success"]
                if not row["success"] and first_failure is None:
                    first_failure = dict(
                        seed=seed, agent=name, member=member, **failure_reason(row, decisions)
                    )
            flags[name] = all(m["success"] for m in members)
            stats["both_repaired"] += flags[name]
            stats["known_export_pairs"] += all(controls)
            case["agents"][name] = dict(
                end_to_end=[m["success"] for m in members], known_export=controls
            )
            pair[name] = dict(
                seed=seed,
                members=members,
                divergence=paired.divergences(members) if decisions["located"] else None,
            )
        key = ("neither", "fresh_only", "frozen_only", "both")[2 * flags["frozen"] + flags["fresh"]]
        matches[key] += 1
        cases.append(case)
        if featured is None or (first_failure and first_failure["seed"] == seed):
            featured = dict(
                seed=seed,
                selection="first_failure" if first_failure else "first_success",
                first_failure=first_failure,
                localization=decisions,
                agents=pair,
            )
    return dict(
        layouts=len(seeds),
        episodes=len(seeds) * len(MEMBERS),
        located_layouts=sum(c["located"] for c in cases),
        manifest_sha256=scale.digest(list(seeds)),
        group_checks_histogram={str(k): v for k, v in sorted(hist.items())},
        policies=policies,
        head_to_head=matches,
        first_failure=first_failure,
        cases=cases,
    ), featured


def artifacts():
    models = repair_checkpoints()
    locator, training_replay = fit_locator()
    locator_hash = scale.digest(locator)
    agents = {
        name: dict(
            label="Frozen level eight" if name == "frozen" else "Scale-trained",
            checkpoint_sha256=scale.digest(model),
            training_layouts=model["training"]["layouts"],
            training_episodes=model["training"]["episodes"],
        )
        for name, model in models.items()
    }
    scores, replay = compare(models, locator["policy"])
    if scale.digest(locator) != locator_hash or any(
        scale.digest(models[name]) != agent["checkpoint_sha256"] for name, agent in agents.items()
    ):
        raise ValueError("Scoring changed a frozen policy.")
    config = dict(
        test_layouts=len(TEST),
        test_seed_range=[TEST.start, TEST.stop - 1],
        training_seed_range=[TRAIN.start, TRAIN.stop - 1],
        exports_per_layout=EXPORTS,
        group_budget=GROUP_BUDGET,
        repair_budget=BUDGET,
        members=list(MEMBERS),
        selection_order="Ascending seed, frozen then fresh, A then B. First test pair if all pass.",
    )
    report = dict(
        format=FORMAT,
        generator_version=LOCALIZATION_VERSION,
        config=config,
        locator={**locator, "checkpoint_sha256": locator_hash},
        agents=agents,
        scores=scores,
        replay_selection={k: replay[k] for k in ("seed", "selection", "first_failure")},
        first_training_failure=training_replay["first_failure"] if training_replay else None,
    )
    return report, {**report, "replay": replay, "training_replay": training_replay}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository or output root")
    parser.add_argument(
        "--check", action="store_true", help="reproduce and compare published bytes"
    )
    parser.add_argument("--metadata", type=Path, help="write timing, runtime and artifact hashes")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a new execution")
    start = time.perf_counter()
    report, browser = artifacts()
    files = {
        "benchmarks/localization-v1.json": json.dumps(report, indent=2) + "\n",
        "site/localization-data.js": "globalThis.PATCHWORK_LOCALIZATION = "
        + json_line(browser)
        + ";\n",
    }
    for filename, output in files.items():
        path = args.root / filename
        body = output.encode()
        if args.check:
            if not path.is_file() or path.read_bytes() != body:
                parser.exit(1, f"Localization artifact differs: {path}\n")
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
                        name: sha256(value.encode()).hexdigest() for name, value in files.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    print(
        json_line(
            dict(
                located=report["scores"]["located_layouts"],
                head_to_head=report["scores"]["head_to_head"],
                replay=report["replay_selection"],
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
