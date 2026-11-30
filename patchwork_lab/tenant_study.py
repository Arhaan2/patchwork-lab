"""Evaluate two released repair agents on paired synthetic tenant export manifests."""

from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

from . import membership_policy, tenant_policy
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .governing_scale_study import _native_failure, _RecordedActions
from .governing_study import artifact_file
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff, transition
from .scale_study import AGENTS, digest
from .tenant_env import TENANT_VERSION, TenantEnv
from .transfer_study import frozen_inputs

FORMAT = "patchwork-tenant-isolation-pilot-v1"
TEST = range(36000, 36064)
REPORT = "benchmarks/tenant-isolation-v1.json"
REPLAY = "benchmarks/tenant-isolation-replay.json"
BROWSER = "site/tenant-isolation-data.js"


def _location_failure(opening, steps):
    if reason := _native_failure(steps):
        return reason
    if not steps or steps[-1]["observation"]["event"] != "report":
        return "The locator did not open the failing export."
    before = opening if len(steps) == 1 else steps[-2]["observation"]
    if before["data"]["candidates"] != [steps[-1]["action"]["component"]]:
        return "The locator selected an export before isolating it."
    return None


def _locate(seed, locator, *, env_type=TenantEnv, member=MEMBERS[0]):
    env = env_type()
    opening, _ = env.reset(seed, member=member)
    recorded = _RecordedActions(env)
    try:
        search = membership_policy.locate(recorded, opening, locator)
    except ValueError:
        if not recorded.steps or (
            not _native_failure(recorded.steps)
            and recorded.steps[-1]["observation"]["remaining"] > 0
        ):
            raise
        search = None
    return opening, recorded.steps, search, _location_failure(opening, recorded.steps)


def _record_counts(grade):
    """Reconcile the native grade against actual record IDs and each consumer's manifest."""
    counts = dict(foreign_before=0, foreign_after=0, authorized_expected=0, authorized_retained=0)
    healthy = {}
    failed = 0
    for row in grade["verifications"]:
        candidates = {r["id"] for r in row["records"]}
        allowed = [r["id"] for r in row["records"] if r["tenant"] in row["allowed_tenants"]]
        before, after = row["before"], row["after"]
        if (
            len(candidates) != len(row["records"])
            or len(set(before)) != len(before)
            or len(set(after)) != len(after)
            or not candidates.issuperset(before + after)
            or allowed != row["expected"]
        ):
            raise ValueError("The exported record evidence disagrees with the fixture manifest.")
        expected = set(allowed)
        counts["foreign_before"] += len(set(before) - expected)
        counts["foreign_after"] += len(set(after) - expected)
        counts["authorized_expected"] += len(expected)
        counts["authorized_retained"] += len(expected.intersection(after))
        failed += after != allowed
        if row["consumer"] != "target":
            outcomes = healthy.setdefault(row["consumer"], [])
            outcomes.append((before == allowed, after == allowed))
    regressions = sum(
        all(before for before, _ in rows) and not all(after for _, after in rows)
        for rows in healthy.values()
    )
    if (
        set(healthy) != {"inheriting", "isolated"}
        or not any(r["consumer"] == "target" for r in grade["verifications"])
        or len(grade["verifications"]) != grade["checks"]
        or failed != grade["failures"]
        or regressions != grade["sibling_regressions"]
        or any(grade[k] != v for k, v in counts.items())
    ):
        raise ValueError("The native grade totals disagree with the export results.")
    return counts


def _outcome(steps):
    last = steps[-1] if steps else {}
    grade = last.get("observation", {}).get("data", {})
    submitted = last.get("action", {}).get("type") == "submit"
    graded = submitted and "passed" in grade
    counts = (
        _record_counts(grade)
        if graded
        else dict(foreign_before=0, foreign_after=0, authorized_expected=0, authorized_retained=0)
    )
    inspected = [
        s["action"]["component"] for s in steps if s["observation"]["event"] == "inspection"
    ]
    cited = graded and (
        grade["citation_correct"]
        and last["action"].get("citation") == grade["expected_contract"]
        and grade["expected_contract"] in inspected
    )
    evidence = graded and (
        grade["evidence_complete"]
        and all(component in inspected for component in grade["active_route"])
    )
    missing = counts["authorized_expected"] - counts["authorized_retained"]
    scope_correct = graded and grade["scope_correct"]
    if len(steps) > BUDGET:
        raise ValueError("Repair transcript exceeds the action budget.")
    success = bool(
        graded
        and grade["passed"]
        and cited
        and evidence
        and scope_correct
        and grade["checks"]
        and not (grade["failures"] or missing or counts["foreign_after"])
        and last["terminated"]
        and not last["truncated"]
    )
    return dict(
        success=success,
        actions=len(steps),
        inspection_count=len(inspected),
        submitted=submitted,
        graded=graded,
        cited=cited,
        evidence_complete=evidence,
        scope_correct=scope_correct,
        scope=grade.get("scope"),
        expected_scope=grade.get("expected_scope"),
        citation=last.get("action", {}).get("citation"),
        checks=grade.get("checks", 0),
        authorized_missing=missing,
        consumer_regressions=grade.get("sibling_regressions", 0),
        transcript_sha256=digest(steps),
        **counts,
    )


def _reason(row, steps):
    if row["success"]:
        return None
    if reason := _native_failure(steps):
        return reason
    if not row["graded"]:
        return "Repair ended without a graded submission."
    if row["foreign_after"]:
        return "An export still contains records outside its tenant manifest."
    if row["authorized_missing"]:
        return "The patch removed records authorized by an export manifest."
    if not row["cited"] or not row["evidence_complete"]:
        return "The repair lacks the inspected governing contract or its evidence trail."
    return "The patch did not satisfy the scope and export checks."


def _episode(steps, row):
    grade = steps[-1]["observation"]["data"] if row["graded"] else None
    return dict(steps=steps, grade=grade, passed=row["success"])


def verify_replay(replay):
    """Apply all recorded actions again, including both members and both repair agents."""
    if set(replay["agents"]) != set(AGENTS):
        raise ValueError("The replay must contain both repair agents.")
    first = None
    for agent in AGENTS:
        pair = replay["agents"][agent]
        if set(pair) != set(MEMBERS):
            raise ValueError("The replay must contain both pair members.")
        for member in MEMBERS:
            ep = pair[member]
            env = TenantEnv()
            initial, _ = env.reset(replay["seed"], member=member)
            if replay["initial"] != initial:
                raise ValueError("Replay opened a different synthetic batch.")
            for step in (*replay["localization"], *ep["steps"]):
                if transition(env, step["action"]) != step:
                    raise ValueError("A replay transition differs from the native environment.")
            row = _outcome(ep["steps"])
            if ep != _episode(ep["steps"], row):
                raise ValueError("Replay verdict or record evidence differs from the native grade.")
            if not row["success"] and first is None:
                first = (agent, member, _reason(row, ep["steps"]))
    miss = _location_failure(replay["initial"], replay["localization"])
    if miss:
        expected = ("first_failure", "localization", None, None, miss)
    elif first is not None:
        expected = ("first_failure", "repair", *first)
    else:
        expected = (
            "first_success",
            "repair",
            AGENTS[0],
            MEMBERS[0],
            "Both agents repaired the pair.",
        )
    if tuple(replay[k] for k in ("selection", "phase", "agent", "member", "reason")) != expected:
        raise ValueError("The replay selection does not match its native outcomes.")


def _scores(cases, first_failure):
    categories = {
        (True, True): "both",
        (True, False): "frozen_only",
        (False, True): "fresh_only",
        (False, False): "neither",
    }
    paired = dict.fromkeys(categories.values(), 0)
    for case in cases:
        wins = tuple(all(r["success"] for r in case["agents"][a].values()) for a in AGENTS)
        paired[categories[wins]] += 1
    agents = {}
    for a in AGENTS:
        pairs = [case["agents"][a] for case in cases]
        rows = [r for p in pairs for r in p.values()]
        agents[a] = dict(
            episodes=len(rows),
            pairs=sum(all(r["success"] for r in p.values()) for p in pairs),
            verified=sum(r["success"] for r in rows),
            max_repair_actions=max(r["actions"] for r in rows),
            by_scope={
                scope: dict(
                    episodes=sum(r["expected_scope"] == scope for r in rows),
                    verified=sum(r["expected_scope"] == scope and r["success"] for r in rows),
                )
                for scope in ("shared", "local")
            },
            **{
                key: sum(r[key] for r in rows)
                for key in (
                    "graded",
                    "submitted",
                    "cited",
                    "evidence_complete",
                    "scope_correct",
                    "checks",
                    "foreign_before",
                    "foreign_after",
                    "authorized_expected",
                    "authorized_retained",
                    "authorized_missing",
                    "consumer_regressions",
                )
            },
        )
    return dict(
        layouts=len(cases),
        agents=agents,
        first_failure=first_failure,
        paired_repairs=paired,
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(c["checks"] for c in cases),
            max_checks=max(c["checks"] for c in cases),
        ),
    )


def compare(locator, models, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Use distinct ascending held-out seeds from 36000 through 36063.")
    frozen = digest([locator, models])
    cases, first, featured = [], None, None
    for seed in seeds:
        initial, location, search, miss = _locate(seed, locator)
        if len(initial["data"]["exports"]) != EXPORTS:
            raise ValueError("The held-out batch has a different export count.")
        checks = sum(s["action"]["type"] == "check_group" for s in location)
        if checks > GROUP_BUDGET:
            raise ValueError("Localization exceeded the group-check budget.")
        case = dict(
            seed=seed,
            checks=checks,
            located=miss is None,
            export=search["export"] if search else None,
            locator_trace_sha256=digest(location),
            agents={},
        )
        episodes = {}
        failure = dict(phase="localization", agent=None, member=None, reason=miss) if miss else None
        for agent in AGENTS:
            pair, saved = {}, {}
            for member in MEMBERS:
                steps = []
                if not miss:
                    env, report = handoff(seed, member, search, env_type=TenantEnv)
                    recorder = _RecordedActions(env)
                    try:
                        tenant_policy.repair(recorder, report, models[agent])
                    except ValueError:
                        if not _native_failure(recorder.steps):
                            raise
                    steps = recorder.steps
                row = pair[member] = _outcome(steps)
                saved[member] = _episode(steps, row)
                if failure is None and not row["success"]:
                    failure = dict(
                        phase="repair", agent=agent, member=member, reason=_reason(row, steps)
                    )
            episodes[agent] = saved
            case["agents"][agent] = pair
        if featured is None or (first is None and failure):
            which = failure or dict(
                phase="repair",
                agent=AGENTS[0],
                member=MEMBERS[0],
                reason="Both agents repaired the pair.",
            )
            featured = dict(
                seed=seed,
                **which,
                selection="first_failure" if failure else "first_success",
                initial=initial,
                localization=location,
                agents=episodes,
            )
            if failure:
                first = dict(seed=seed, **failure)
        cases.append(case)
    if digest([locator, models]) != frozen:
        raise ValueError("Evaluation changed a released repair agent or the locator.")
    verify_replay(featured)
    featured["replayed"] = True
    return _scores(cases, first), cases, featured


def run(root, check=False):
    locator, models, _ = frozen_inputs(root)
    scores, cases, replay = compare(locator, models)
    common = dict(
        format=FORMAT,
        generator_version=TENANT_VERSION,
        scores=scores,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            test_manifest_sha256=digest(list(TEST)),
            exports_per_layout=EXPORTS,
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            agents=list(AGENTS),
            members=list(MEMBERS),
            tenant_training_episodes=0,
            failure_order="Ascending seed, localization, level-eight then scale-trained, A then B.",
        ),
        checkpoints=dict(
            locator_sha256=digest(locator), agents={a: digest(models[a]) for a in AGENTS}
        ),
    )
    outputs = {
        REPORT: json_line({**common, "cases": cases, "replay_sha256": digest(replay)}) + "\n",
        REPLAY: json_line(replay) + "\n",
        BROWSER: "globalThis.PATCHWORK_TENANT = " + json_line({**common, "replay": replay}) + ";\n",
    }
    return scores, {p: artifact_file(root, p, data, check) for p, data in outputs.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="rerun and verify canonical artifacts")
    mode.add_argument("--replay", action="store_true", help="execute the featured paired episode")
    mode.add_argument("--metadata", type=Path, help="record CPU runtime and artifact hashes")
    args = parser.parse_args(argv)
    if args.replay:
        replay = json.loads((args.root / REPLAY).read_bytes())
        verify_replay(replay)
        print(f"{replay['selection']}  seed {replay['seed']}  {replay['reason']}")
        for agent in AGENTS:
            for member, ep in replay["agents"][agent].items():
                grade = ep["grade"]
                if grade is None:
                    print(f"{agent}/{member}  no graded submission")
                    continue
                print(
                    f"{agent}/{member}  {grade['scope']}  {'passed' if ep['passed'] else 'failed'}"
                )
                # One concrete batch for each consumer; the saved grade contains all batches.
                seen = set()
                for row in grade["verifications"]:
                    if row["consumer"] not in seen:
                        seen.add(row["consumer"])
                        print(
                            f"  {row['consumer']}  expected {row['expected']}  "
                            f"before {row['before']}  after {row['after']}"
                        )
        return 0
    start = time.perf_counter()
    scores, hashes = run(args.root, args.check)
    if args.metadata:
        metadata = dict(
            format=FORMAT,
            python=platform.python_version(),
            os=platform.system(),
            machine=platform.machine(),
            device="CPU",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256=hashes,
        )
        args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")
    print(json_line(scores))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
