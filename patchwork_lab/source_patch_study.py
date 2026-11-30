"""Paired telemetry source writing and frozen numeric edits on fresh governing contracts."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import platform
import time
from pathlib import Path

from . import governing_learning, governing_study, source_learning
from . import governing_scale_study as scaled
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .governing_env import GOVERNING_VERSION
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff, transition
from .scale_study import AGENTS, digest
from .source_env import SourcePatchEnv

FORMAT = "patchwork-telemetry-source-pilot-v1"
TEST = range(33000, 33064)
ARMS = ("numeric", "source")
REPORT = "benchmarks/source-patch-v1.json"
REPLAY = "benchmarks/source-patch-replay.json"
BROWSER = "site/source-patch-data.js"
CHECKPOINT_DIR = "benchmarks/source-patch-checkpoints"


def _seeds(seeds):
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Choose distinct ascending held-out seeds from 33000 through 33063.")
    return seeds


def _run(seed, member, search, parent, governing, writer=None):
    env, initial = handoff(seed, member, search, env_type=SourcePatchEnv)
    recording = scaled._RecordedActions(env)
    try:
        if writer is None:
            governing_learning.repair(recording, initial, *parent, governing)
        else:
            source_learning.repair(recording, initial, *parent, governing, writer)
    except ValueError:
        if not scaled._native_failure(recording.steps):
            raise
    return recording.steps


def before_training(locator, parents, governing, seeds=TEST):
    """Measure baseline trajectories before writer fitting; no held-out rewards enter the fit."""
    seals = {}
    for seed in _seeds(seeds):
        _, location, search, reason = scaled._locate(seed, locator)
        seals[seed] = {
            "locator": digest(location),
            "agents": {
                a: {
                    m: digest([] if reason else _run(seed, m, search, parents[a], governing[a]))
                    for m in MEMBERS
                }
                for a in AGENTS
            },
        }
    return seals


def _row(steps, arm):
    row = scaled.member_outcome(steps)
    terminal = steps[-1] if steps else {}
    grade = terminal.get("observation", {}).get("data", {})
    action = terminal.get("action", {})
    source = action.get("source")
    if row["submitted"]:
        if arm == "source" and not (
            action.get("edit") == "source" and isinstance(source, str) and "factor" not in action
        ):
            raise ValueError("Source writers must submit their own converter module.")
        if arm == "numeric" and (source is not None or action.get("edit") != "factor"):
            raise ValueError("The numeric comparator must submit a numeric factor edit.")
    if arm == "source" and row["graded"] and source != grade["source_after"]:
        raise ValueError("The grader recorded a different submitted module.")
    return {
        **row,
        "source_sha256": hashlib.sha256(source.encode()).hexdigest()
        if source is not None
        else None,
        "invalid_source": grade.get("source_valid") is False,
        "runtime_error": grade.get("source_valid") is True and grade.get("execution_errors", 0) > 0,
        "execution_errors": grade.get("execution_errors", 0),
        "source_error": grade.get("source_error"),
    }


def _cause(row, steps):
    if row["invalid_source"]:
        return "invalid source: " + row["source_error"]
    if row["runtime_error"]:
        return "converter execution: " + row["source_error"]
    return scaled._repair_failure(row, steps)


def _episode(steps, row):
    grade = steps[-1]["observation"]["data"] if steps else {}
    before = grade.get("source_before", "")
    after = grade.get("source_after", "")
    patch = (
        "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile="installed/convert.py",
                tofile=steps[-1]["action"].get("component", "submitted/convert.py"),
            )
        )
        if steps
        else ""
    )
    return dict(
        steps=steps,
        grade=grade,
        source_before=before,
        source_after=after,
        diff=patch,
        passed=row["success"],
    )


def verify_replay(replay):
    """Reapply the selected episode and its matched controls using actual environment actions."""
    if set(replay["members"]) != set(MEMBERS):
        raise ValueError("The replay needs both members of the pair.")
    for member in MEMBERS:
        arms = replay["members"][member]
        if set(arms) != set(ARMS):
            raise ValueError("The replay needs both submission methods.")
        for arm, episode in arms.items():
            env = SourcePatchEnv(budget=BUDGET, group_budget=GROUP_BUDGET)
            opening, _ = env.reset(replay["seed"], member=member)
            if opening != replay["initial"]:
                raise ValueError("Replay opened a different batch.")
            for recorded in (*replay["localization"], *episode["steps"]):
                if transition(env, recorded["action"]) != recorded:
                    raise ValueError("A replay transition differs from its native record.")
            row = _row(episode["steps"], arm)
            if _episode(episode["steps"], row) != episode:
                raise ValueError(
                    "The replay grade, verdict or diff differs from its native record."
                )
    if replay["phase"] == "repair":
        selected = replay["members"][replay["member"]][replay["arm"]]
        if replay["selection"] == "first_failure":
            expected_reason = _cause(_row(selected["steps"], replay["arm"]), selected["steps"])
            if selected["passed"] or replay["reason"] != expected_reason:
                raise ValueError("The selected repair does not reproduce the reported failure.")
        elif replay["selection"] != "first_success" or not all(
            episode["passed"] for arms in replay["members"].values() for episode in arms.values()
        ):
            raise ValueError("The selected example is not a verified paired success.")


def _pair(seed, agent, search, reason, parents, governing, writers, sealed):
    members, records = {}, {}
    for member in MEMBERS:
        rows = members[member] = {}
        runs = records[member] = {}
        for arm in ARMS:
            writer = writers[agent] if arm == "source" else None
            steps = (
                []
                if reason
                else _run(seed, member, search, parents[agent], governing[agent], writer)
            )
            rows[arm] = _row(steps, arm)
            runs[arm] = steps
        if rows["numeric"]["transcript_sha256"] != sealed[member]:
            raise ValueError("The frozen numeric baseline changed after writer training.")
        traces = [[s for s in runs[a] if s["action"]["type"] == "inspect"] for a in ARMS]
        if traces[0] != traces[1]:
            raise ValueError("Source and numeric counterparts investigated different records.")
        if reason is None and all(row["submitted"] for row in rows.values()):
            if len(traces[0]) != 9:
                raise ValueError("The submitted patch did not follow the nine-record route.")
            numeric, source = (runs[a][-1] for a in ARMS)
            if rows["numeric"]["graded"] and rows["source"]["graded"]:
                for key in ("checked_inputs", "checks", "baseline_failures", "expected_contract"):
                    if numeric["observation"]["data"][key] != source["observation"]["data"][key]:
                        raise ValueError("The two submissions received different grading fixtures.")
        rows["inspection_count"] = len(traces[0])
        rows["inspection_sha256"] = digest(traces[0])
    return members, records


def compare(locator, parents, governing, writers, seals, seeds=TEST):
    cases, featured, first = [], None, None
    for seed in _seeds(seeds):
        opening, location, search, reason = scaled._locate(seed, locator)
        if digest(location) != seals[seed]["locator"]:
            raise ValueError("The one-clue search changed after writer training.")
        case = dict(
            seed=seed,
            located=reason is None,
            export=search["export"] if search else None,
            checks=location[-1]["info"]["group_checks"] if location else 0,
            locator_trace_sha256=digest(location),
            agents={},
        )
        for agent in AGENTS:
            members, runs = _pair(
                seed,
                agent,
                search,
                reason,
                parents,
                governing,
                writers,
                seals[seed]["agents"][agent],
            )
            case["agents"][agent] = members
            if first is not None:
                continue
            failed = next(
                ((m, a) for m in MEMBERS for a in ARMS if not members[m][a]["success"]), None
            )
            if reason:
                first = dict(
                    seed=seed,
                    phase="localization",
                    agent=None,
                    member=MEMBERS[0],
                    arm=None,
                    reason=reason,
                )
            elif failed:
                m, a = failed
                first = dict(
                    seed=seed,
                    phase="repair",
                    agent=agent,
                    member=m,
                    arm=a,
                    reason=_cause(members[m][a], runs[m][a]),
                )
            if first or featured is None:
                featured = dict(
                    **(
                        first
                        or dict(
                            seed=seed,
                            phase="repair",
                            agent=agent,
                            member=MEMBERS[0],
                            arm="source",
                            reason="Both paired repairs passed.",
                        )
                    ),
                    selection="first_failure" if first else "first_success",
                    initial=opening,
                    localization=location,
                    members={
                        m: {a: _episode(runs[m][a], members[m][a]) for a in ARMS} for m in MEMBERS
                    },
                )
        cases.append(case)
    verify_replay(featured)
    featured["replayed"] = True
    agents, paired_repairs = {}, {}
    for agent in AGENTS:
        agents[agent] = {}
        paired_repairs[agent] = dict(both=0, numeric_only=0, source_only=0, neither=0)
        for case in cases:
            pair = case["agents"][agent]
            numeric, source = (all(pair[m][arm]["success"] for m in MEMBERS) for arm in ARMS)
            category = {
                (True, True): "both",
                (True, False): "numeric_only",
                (False, True): "source_only",
                (False, False): "neither",
            }[numeric, source]
            paired_repairs[agent][category] += 1
        for arm in ARMS:
            pairs = [[c["agents"][agent][m][arm] for m in MEMBERS] for c in cases]
            rows = [r for pair in pairs for r in pair]
            agents[agent][arm] = dict(
                episodes=len(rows),
                pairs=sum(all(r["success"] for r in pair) for pair in pairs),
                verified=sum(r["success"] for r in rows),
                max_repair_actions=max(r["actions"] for r in rows),
                invalid_sources=sum(r["invalid_source"] for r in rows),
                runtime_error_episodes=sum(r["runtime_error"] for r in rows),
                **{
                    k: sum(r[k] for r in rows)
                    for k in (
                        "submitted",
                        "cited",
                        "behavioral_passed",
                        "checks",
                        "failures",
                        "consumers_checked",
                        "consumer_regressions",
                        "execution_errors",
                    )
                },
                by_contract_factor={
                    str(factor): dict(
                        episodes=sum(r["expected_factor"] == factor for r in rows),
                        verified=sum(r["expected_factor"] == factor and r["success"] for r in rows),
                    )
                    for factor in (1000, 1024)
                },
                by_submitted_scope={
                    scope: dict(
                        episodes=sum(r["scope"] == scope for r in rows),
                        verified=sum(r["scope"] == scope and r["success"] for r in rows),
                    )
                    for scope in ("shared", "local")
                },
            )
    scores = dict(
        layouts=len(cases),
        agents=agents,
        paired_repairs=paired_repairs,
        first_failure=first,
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(c["checks"] for c in cases),
            max_checks=max(c["checks"] for c in cases),
        ),
    )
    return scores, cases, featured


def run(root, check=False):
    locator, parents, governing = scaled.released(root)
    initial = digest([locator, parents, governing])
    seals = before_training(locator, parents, governing)
    writers = {a: source_learning.fit(*parents[a], governing[a], locator) for a in AGENTS}
    writer_hashes = {a: digest(w) for a, w in writers.items()}
    scores, cases, replay = compare(locator, parents, governing, writers, seals)
    if initial != digest([locator, parents, governing]) or writer_hashes != {
        a: digest(w) for a, w in writers.items()
    }:
        raise ValueError("A frozen checkpoint changed during the study.")
    common = dict(
        format=FORMAT,
        generator_version=GOVERNING_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            training_seed_range=[source_learning.TRAIN.start, source_learning.TRAIN.stop - 1],
            test_manifest_sha256=digest(list(TEST)),
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            members=list(MEMBERS),
            agents=list(AGENTS),
            arms=list(ARMS),
            failure_order=(
                "Ascending seed, location, level-eight then scale-trained, "
                "A then B, numeric then source."
            ),
        ),
        checkpoints=dict(
            locator_sha256=digest(locator),
            agents={
                a: {
                    **governing_learning._parents(*parents[a]),
                    "governing_checkpoint_sha256": digest(governing[a]),
                    "writer_checkpoint_sha256": writer_hashes[a],
                }
                for a in AGENTS
            },
        ),
        training={a: w["training"] for a, w in writers.items()},
        baseline_pretraining=dict(
            episodes=len(TEST) * len(AGENTS) * len(MEMBERS), transcripts_sha256=digest(seals)
        ),
        scores=scores,
    )
    outputs = {
        REPORT: json_line(
            {
                **common,
                "cases": cases,
                "replay_selection": replay["selection"],
                "replay_sha256": digest(replay),
            }
        )
        + "\n",
        REPLAY: json_line(replay) + "\n",
        BROWSER: "globalThis.PATCHWORK_SOURCE_PATCH = "
        + json_line({**common, "replay": replay})
        + ";\n",
        **{f"{CHECKPOINT_DIR}/{a}.json": json_line(w) for a, w in writers.items()},
    }
    hashes = {
        p: governing_study.artifact_file(root, p, value, check) for p, value in outputs.items()
    }
    return scores, hashes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--metadata", type=Path, help="record runtime and artifact hashes")
    mode.add_argument("--check", action="store_true", help="reproduce all canonical artifacts")
    mode.add_argument("--replay", action="store_true", help="execute the saved featured episode")
    args = parser.parse_args(argv)
    if args.replay:
        replay = json.loads((args.root / REPLAY).read_bytes())
        verify_replay(replay)
        print(
            f"{replay['selection']}  seed {replay['seed']}  "
            f"agent {replay['agent']}  member {replay['member']}"
        )
        print(replay["reason"])
        for member, arms in replay["members"].items():
            print(f"System {member.upper()}")
            for arm, episode in arms.items():
                d = episode["grade"]
                print(
                    f"  {arm} {'passed' if episode['passed'] else 'failed'}  "
                    f"{d.get('failures', 0)} failed checks  "
                    f"{d.get('sibling_regressions', 0)} consumer regressions"
                )
                if arm == "source":
                    print(episode["diff"], end="")
        return 0
    start = time.perf_counter()
    scores, hashes = run(args.root, args.check)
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
                    artifact_sha256=hashes,
                ),
                indent=2,
            )
            + "\n"
        )
    print(json_line(scores))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
