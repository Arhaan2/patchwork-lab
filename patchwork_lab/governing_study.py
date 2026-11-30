"""Compare schema-based contract selection with the frozen telemetry repair policies."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

from . import (
    edit_study,
    factor_env,
    factor_learning,
    factor_study,
    governing_env,
    governing_learning,
)
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff
from .scale_study import AGENTS, digest
from .transfer_study import search_view

FORMAT = "patchwork-governing-contract-study-v1"
TEST = range(26000, 26064)
ARMS = ("baseline", "updated")
PRIOR = {"mixed": (factor_env.FactorEnv, factor_study.TEST)}
PRIOR.update({k: (edit_study.ENV[k], seeds) for k, seeds in edit_study.TEST.items()})
FACTOR_REPORT_SHA = "aab45390a6fd46bc4400a1912b810a6eae4c19a6d480d4dcd2633fadfed26bc4"


def released(root):
    locator, models, directions, _ = factor_study.released(root)
    raw = (root / "benchmarks/factor-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != FACTOR_REPORT_SHA:
        raise ValueError("The previous factor scorecard differs from the released benchmark.")
    archive = json.loads(raw)
    factors = {}
    for agent in AGENTS:
        data = (root / f"benchmarks/factor-checkpoints/{agent}.json").read_bytes()
        factors[agent] = json.loads(data)
        if not (
            hashlib.sha256(data).hexdigest()
            == digest(factors[agent])
            == archive["agents"][agent]["factor_checkpoint_sha256"]
            == governing_learning.FACTOR_CHECKPOINTS[agent]
        ):
            raise ValueError(f"The {agent} factor checkpoint differs from its released record.")
    parents = {name: (models[name], directions[name], factors[name]) for name in AGENTS}
    return locator, parents, archive


def run_member(seed, member, search, parents, adapter=None, env_type=governing_env.GoverningEnv):
    env, report = handoff(seed, member, search, env_type=env_type)
    if adapter is None:
        return factor_learning.repair(env, report, *parents)
    return governing_learning.repair(env, report, *parents, adapter)


def before_training(locator, parents, seeds=TEST):
    """Measure the current policies on every paired incident before fitting either adapter."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Use distinct, ascending governing-contract evaluation layouts.")
    seals = []
    for seed in seeds:
        search = factor_study.locate(seed, governing_env.GoverningEnv, locator)
        agents = {}
        for agent in AGENTS:
            members = {}
            for member in MEMBERS:
                run = run_member(seed, member, search, parents[agent])
                members[member] = dict(success=run["success"], transcript_sha256=digest(run))
            agents[agent] = members
        seals.append(dict(seed=seed, agents=agents))
    return seals


def decision(run):
    grade = run["grade"]
    inspections = [
        step["observation"]["data"]["component"]
        for step in run["trace"]
        if step["action"]["type"] == "inspect"
        and step["observation"]["data"]["kind"] == "unit_contract"
    ]
    # A submitted guess and a contract actually followed are distinct observations.
    return dict(
        inspected_contract=inspections[-1] if inspections else None,
        citation=grade["cited_contract"],
        factor=grade["factor"],
        behavioral_passed=grade["behavioral_passed"],
        citation_correct=grade["citation_correct"],
        passed=grade["passed"],
        boundary=grade["boundary"],
    )


def episode_row(run):
    outcome = decision(run)
    grade = run["grade"]
    return dict(
        **edit_study.episode_row(run),
        inspected_contract=outcome["inspected_contract"],
        identified=outcome["inspected_contract"] == grade["expected_contract"],
        cited=outcome["citation_correct"],
        citation=outcome["citation"],
        factor=outcome["factor"],
        behavioral_passed=outcome["behavioral_passed"],
        scope_correct=grade["scope_correct"],
        edit_correct=grade["edit_correct"],
        boundary=outcome["boundary"],
        repair_actions=len(run["trace"]) + int(run["evaluator_stop"] is not None),
    )


def control_episode(seed, member, search):
    env, report = handoff(seed, member, search, env_type=governing_env.GoverningEnv)
    control = governing_env.reference_repair(env, report)
    grade = control["grade"]
    if not (
        control["success"]
        and grade["citation_correct"]
        and grade["behavioral_passed"]
        and not grade["sibling_regressions"]
    ):
        raise ValueError(f"The public reference failed on governing pair {seed}/{member}.")
    return {**control, "initial": report}


def failure_key(seed, agent, member, arm):
    return dict(domain="governing", seed=seed, agent=agent, member=member, arm=arm)


def replay_view(search, key, controls, selected, *, selection):
    members = {}
    decisions = {}
    for member, runs in selected.items():
        ref = controls[member]
        consumer = next(
            s["observation"]["data"]
            for s in ref["trace"]
            if s["observation"]["data"].get("kind") == "consumer"
        )
        decisions[member] = dict(
            active_schema=consumer["active_schema"],
            options=consumer["contract_options"],
            expected_contract=ref["grade"]["expected_contract"],
            expected_factor=ref["grade"]["expected_factor"],
            **{arm: decision(run) for arm, run in runs.items()},
        )
        members[member] = {**runs, "control": ref}
    report = search["selection"]["observation"]["data"]
    return dict(
        **key,
        selection=selection,
        localization=search_view(search),
        reading=report["fixture"]["reading"],
        expected=report["expected"],
        installed_factor=controls[MEMBERS[0]]["grade"]["installed_factor"],
        members=members,
        decisions=decisions,
    )


def compare(locator, parents, adapters, seals):
    cases = []
    first = dict.fromkeys(ARMS)
    replay = None
    for seal in seals:
        seed = seal["seed"]
        search = factor_study.locate(seed, governing_env.GoverningEnv, locator)
        case = factor_study.case_header(seed, search, factor_study.certify(search, locator))
        controls = {m: control_episode(seed, m, search) for m in MEMBERS}
        case["control"] = {
            m: {
                k: ref["grade"][k]
                for k in (
                    "passed",
                    "checks",
                    "sibling_regressions",
                    "expected_contract",
                    "expected_factor",
                )
            }
            for m, ref in controls.items()
        }
        for agent in AGENTS:
            rows, selected = [], {}
            for member in MEMBERS:
                row = dict(member=member)
                runs = {}
                for arm in ARMS:
                    adapter = adapters[agent] if arm == "updated" else None
                    run = run_member(seed, member, search, parents[agent], adapter)
                    runs[arm] = run
                    result = row[arm] = episode_row(run)
                    if arm == "baseline" and any(
                        result[k] != v for k, v in seal["agents"][agent][member].items()
                    ):
                        raise ValueError("A frozen baseline differs from its pretraining record.")
                    if any(
                        run["grade"][k] != case["control"][member][k]
                        for k in ("expected_contract", "expected_factor")
                    ):
                        raise ValueError("Matched arms received different governing contracts.")
                    if not run["success"] and first[arm] is None:
                        first[arm] = failure_key(seed, agent, member, arm)
                rows.append(row)
                selected[member] = runs
            case["agents"][agent] = rows
            # Replays contain all observations for both arms and both members of one layout.
            # Retain the first pair if no policy fails, and replace it on the first failure.
            if replay is None or replay["selection"] == "first_pair":
                key = next(
                    (
                        failure_key(seed, agent, row["member"], arm)
                        for row in rows
                        for arm in ARMS
                        if not row[arm]["success"]
                    ),
                    None,
                )
                if key:
                    replay = replay_view(search, key, controls, selected, selection="first_failure")
                elif replay is None:
                    replay = replay_view(
                        search,
                        failure_key(seed, agent, MEMBERS[0], "updated"),
                        controls,
                        selected,
                        selection="first_pair",
                    )
        cases.append(case)
    return cases, first, replay


def scores(cases):
    agents = {}
    for agent in AGENTS:
        pairs = [case["agents"][agent] for case in cases]
        agents[agent] = {}
        for arm in ARMS:
            rows = [row[arm] for pair in pairs for row in pair]
            agents[agent][arm] = {
                **edit_study.summarize(pairs, arm),
                **{
                    k: sum(row[k] for row in rows)
                    for k in ("identified", "cited", "scope_correct", "edit_correct")
                },
                "behavioral_passes": sum(row["behavioral_passed"] for row in rows),
                "max_repair_actions": max(row["repair_actions"] for row in rows),
            }
    controls = [row for case in cases for row in case["control"].values()]
    return dict(
        layouts=len(cases),
        agents=agents,
        locator=dict(
            located=sum(case["located"] for case in cases),
            checks=sum(case["checks"] for case in cases),
            exports_verified=sum(case["bound"]["exports_verified"] for case in cases),
            max_possible_checks=max(case["bound"]["max_checks"] for case in cases),
        ),
        control=dict(
            episodes=len(controls),
            verified=sum(row["passed"] for row in controls),
            pairs=sum(all(row["passed"] for row in case["control"].values()) for case in cases),
            consumer_regressions=sum(row["sibling_regressions"] for row in controls),
        ),
    )


def legacy(locator, parents, adapters, archive):
    """Rerun old layouts and compare complete native episodes to their released fingerprints."""
    cases, totals = {}, {}
    for domain, (env_type, seeds) in PRIOR.items():
        cases[domain] = []
        counts = {
            name: dict(archived_transcripts=0, pairs=0, consumer_regressions=0) for name in AGENTS
        }
        for seed, prior in zip(seeds, archive["cases"][domain], strict=True):
            search = factor_study.locate(seed, env_type, locator)
            if (
                seed != prior["seed"]
                or search["export"] != prior["export"]
                or (len(search["checks"]) != prior["checks"])
            ):
                raise ValueError(f"The released {domain} layout or locator changed.")
            case = dict(seed=seed, agents={})
            for agent in AGENTS:
                members = {}
                for member, archived in zip(MEMBERS, prior["agents"][agent], strict=True):
                    expected = archived["updated"]["transcript_sha256"]
                    baseline = run_member(seed, member, search, parents[agent], env_type=env_type)
                    updated = run_member(
                        seed, member, search, parents[agent], adapters[agent], env_type=env_type
                    )
                    if (
                        archived["member"] != member
                        or baseline != updated
                        or digest(updated) != expected
                    ):
                        raise ValueError(
                            f"The {domain} episode changed for {seed}/{agent}/{member}."
                        )
                    members[member] = dict(
                        transcript_sha256=expected,
                        success=updated["success"],
                        sibling_regressions=updated["grade"]["sibling_regressions"],
                    )
                    counts[agent]["archived_transcripts"] += 1
                    counts[agent]["consumer_regressions"] += updated["grade"]["sibling_regressions"]
                counts[agent]["pairs"] += all(m["success"] for m in members.values())
                case["agents"][agent] = members
            cases[domain].append(case)
        totals[domain] = dict(layouts=len(seeds), agents=counts)
    return cases, totals


def artifacts(locator, parents, archive, seals):
    frozen_inputs = digest([locator, parents])
    adapters = {agent: governing_learning.fit(*parents[agent], locator) for agent in AGENTS}
    digests = {agent: digest(adapter) for agent, adapter in adapters.items()}
    cases, first, replay = compare(locator, parents, adapters, seals)
    old_cases, old_scores = legacy(locator, parents, adapters, archive)
    if frozen_inputs != digest([locator, parents]) or any(
        digest(adapters[agent]) != digests[agent] for agent in AGENTS
    ):
        raise ValueError("Training or evaluation modified a frozen policy.")
    info = dict(
        format=FORMAT,
        generator_version=governing_env.GOVERNING_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            training_seed_range=[governing_learning.TRAIN.start, governing_learning.TRAIN.stop - 1],
            legacy_seed_ranges={k: [s.start, s.stop - 1] for k, (_, s) in PRIOR.items()},
            test_manifest_sha256=digest(list(TEST)),
            members=list(MEMBERS),
            agents=list(AGENTS),
            arms=list(ARMS),
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            replay_order=(
                "Ascending held-out layout, level-eight then scale-trained, "
                "member A then B, baseline then updated."
            ),
        ),
        baseline_pretraining=dict(
            episodes=len(seals) * len(AGENTS) * len(MEMBERS), transcripts_sha256=digest(seals)
        ),
        locator_sha256=digest(locator),
        legacy_factor_report_sha256=FACTOR_REPORT_SHA,
        agents={
            a: dict(
                base_checkpoint_sha256=digest(parents[a][0]),
                direction_checkpoint_sha256=digest(parents[a][1]),
                factor_checkpoint_sha256=digest(parents[a][2]),
                governing_checkpoint_sha256=digests[a],
            )
            for a in AGENTS
        },
        training={a: adapters[a]["training"] for a in AGENTS},
        scores=dict(
            governing=scores(cases),
            legacy=old_scores,
            first_failure={k: replay[k] for k in ("domain", "seed", "agent", "member", "arm")}
            if replay["selection"] == "first_failure"
            else None,
            first_updated_failure=first["updated"],
        ),
    )
    return (
        {**info, "cases": {"governing": cases, **old_cases}},
        {**info, "replay": replay},
        adapters,
    )


def artifact_file(root, filename, content, check):
    path = root / filename
    data = content.encode()
    if check:
        if not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"Governing-contract artifact differs at {path}.")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="reproduce and check artifact bytes")
    mode.add_argument("--metadata", type=Path, help="record runtime, platform and artifact hashes")
    mode.add_argument("--baseline-only", action="store_true", help="score only the frozen policies")
    args = parser.parse_args(argv)
    start = time.perf_counter()
    locator, parents, archive = released(args.root)
    seals = before_training(locator, parents)
    if args.baseline_only:
        print(json_line(dict(layouts=len(seals), transcripts_sha256=digest(seals))))
        return 0
    filename = "benchmarks/governing-baseline.json"
    fingerprints = {
        filename: artifact_file(args.root, filename, json_line(seals) + "\n", args.check)
    }
    report, browser, adapters = artifacts(locator, parents, archive, seals)
    outputs = {
        "benchmarks/governing-v1.json": json_line(report) + "\n",
        "site/governing-data.js": "globalThis.PATCHWORK_GOVERNING = " + json_line(browser) + ";\n",
        **{f"benchmarks/governing-checkpoints/{n}.json": json_line(a) for n, a in adapters.items()},
    }
    for path, content in outputs.items():
        fingerprints[path] = artifact_file(args.root, path, content, args.check)
    if args.metadata:
        metadata = dict(
            format=FORMAT,
            python=platform.python_version(),
            os=platform.system(),
            machine=platform.machine(),
            device="CPU",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256=fingerprints,
        )
        args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")
    print(json_line(report["scores"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
