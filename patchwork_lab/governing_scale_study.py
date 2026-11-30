"""Evaluate both released governing-contract policies on 3,000 fresh matched layouts."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

from . import governing_learning, governing_study, membership_policy
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .governing_env import GOVERNING_VERSION, GoverningEnv
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff, transition
from .scale_study import AGENTS, digest

FORMAT = "patchwork-governing-contract-scale-v1"
TEST = range(27000, 30000)
REPORT = "benchmarks/governing-scale-v1.json"
GOVERNING_CHECKPOINTS = {
    "frozen": "99061f35171249e502b6845bd194bf0f86bce00ca47b52069b245fe1e22e6cf5",
    "fresh": "4631110061ab72b9b0eb777d037e5cef3b3b17ec18ad835922f4d24a2a9727ce",
}


def released(root):
    """Authenticate each checkpoint in the frozen locator and repair policy chain."""
    locator, parents, _ = governing_study.released(root)
    adapters = {}
    for agent in AGENTS:
        raw = (root / f"benchmarks/governing-checkpoints/{agent}.json").read_bytes()
        adapter = json.loads(raw)
        if not hashlib.sha256(raw).hexdigest() == digest(adapter) == GOVERNING_CHECKPOINTS[agent]:
            raise ValueError(f"The {agent} governing checkpoint differs from its release.")
        expected = governing_learning._parents(*parents[agent])
        if any(adapter.get(k) != v for k, v in expected.items()) or (
            digest(locator) != adapter["locator_sha256"]
        ):
            raise ValueError(f"The {agent} governing checkpoint has different parents.")
        adapters[agent] = adapter
    return locator, parents, adapters


class _RecordedActions:
    """Keep native transitions even when a frozen policy stops on a terminal error."""

    def __init__(self, env):
        self.env = env
        self.steps = []

    def step(self, action):
        result = self.env.step(action)
        observation, reward, terminated, truncated, info = result
        self.steps.append(
            dict(
                action=action,
                observation=observation,
                reward=reward,
                terminated=terminated,
                truncated=truncated,
                info=info,
            )
        )
        return result


def _native_failure(steps):
    if not steps:
        return None
    last = steps[-1]
    if last["truncated"]:
        return "action budget exhausted"
    if last["observation"]["event"] == "error":
        return last["observation"]["data"]["message"]
    return None


def _locate(seed, locator):
    env = GoverningEnv(budget=BUDGET, group_budget=GROUP_BUDGET)
    opening, _ = env.reset(seed, member=MEMBERS[0])
    recording = _RecordedActions(env)
    try:
        search = membership_policy.locate(recording, opening, locator)
    except ValueError:
        reason = _native_failure(recording.steps)
        if not reason and recording.steps:
            last = recording.steps[-1]["observation"]
            if last["remaining"] == 0 and len(last["data"].get("candidates", [])) > 1:
                reason = "check budget exhausted before isolation"
        if not reason:
            raise
        return opening, recording.steps, None, reason
    reason = None
    if not search["located"] or search["remaining"] != [search["export"]]:
        reason = "failing export was not isolated"
    if len(search["checks"]) > GROUP_BUDGET:
        reason = "group check budget exceeded"
    return opening, recording.steps, search, reason


def _member(seed, member, search, parents, adapter):
    # handoff independently resets and checks every saved search transition on this member.
    env, initial = handoff(seed, member, search, env_type=GoverningEnv)
    recording = _RecordedActions(env)
    try:
        governing_learning.repair(recording, initial, *parents, adapter)
    except ValueError:
        if not _native_failure(recording.steps):
            raise
    return recording.steps


def member_outcome(steps):
    terminal = steps[-1] if steps else None
    action = terminal["action"] if terminal else {}
    data = terminal["observation"]["data"] if terminal else {}
    graded = "passed" in data
    citation = action.get("citation")
    inspected = [
        s["observation"]["data"]["component"]
        for s in steps
        if s["observation"]["event"] == "inspection"
        and s["observation"]["data"]["kind"] == "unit_contract"
    ]
    expected = data.get("expected_contract")
    cited = bool(
        graded and data["citation_correct"] and citation == expected and citation in inspected
    )
    if graded and (data["cited_contract"] != citation or data["citation_correct"] != cited):
        raise ValueError(
            "The submitted citation or inspected evidence differs from the native grade."
        )
    regressions = data.get("sibling_regressions", 0)
    success = bool(
        graded
        and data["passed"]
        and data["behavioral_passed"]
        and cited
        and not regressions
        and terminal["terminated"]
        and not terminal["truncated"]
        and len(steps) <= BUDGET
    )
    return dict(
        actions=len(steps),
        submitted=action.get("type") == "submit",
        graded=graded,
        scope=data.get("scope"),
        factor=action.get("factor"),
        expected_factor=data.get("expected_factor"),
        expected_contract=expected,
        citation=citation,
        cited=cited,
        identified=expected is not None and expected in inspected,
        behavioral_passed=data.get("behavioral_passed", False),
        checks=data.get("checks", 0),
        failures=data.get("failures", 0),
        consumers_checked=data.get("siblings", 0),
        consumer_regressions=regressions,
        success=success,
        transcript_sha256=digest(steps),
    )


def _repair_failure(row, steps):
    if row["success"]:
        return None
    if not steps:
        return "locator failed"
    if reason := _native_failure(steps):
        return reason
    if row["actions"] > BUDGET:
        return "repair action budget exceeded"
    if row["consumer_regressions"]:
        return "healthy consumer regressed"
    if not row["cited"]:
        return "missing or incorrect governing-contract citation"
    return "repair did not pass native grading"


def verify_replay(replay):
    """Execute the same failed episode again and require identical public transitions."""
    env = GoverningEnv(budget=BUDGET, group_budget=GROUP_BUDGET)
    initial, _ = env.reset(replay["seed"], member=replay["member"])
    if initial != replay["initial"]:
        raise ValueError("Failure replay did not reproduce the initial batch.")
    for original in [*replay["localization"], *replay["repair"]]:
        if transition(env, original["action"]) != original:
            raise ValueError("A failure replay transition differs from the recorded episode.")


def _failure(seed, phase, agent, member, reason, opening, location, repair):
    replay = dict(
        seed=seed,
        phase=phase,
        agent=agent,
        member=member,
        reason=reason,
        initial=opening,
        localization=location,
        repair=repair,
    )
    verify_replay(replay)
    replay["replayed"] = True
    return replay


def _scores(cases, replay):
    agents = {}
    for agent in AGENTS:
        pairs = [c["agents"][agent] for c in cases]
        rows = [row for pair in pairs for row in pair.values()]
        agents[agent] = dict(
            episodes=len(rows),
            pairs=sum(all(r["success"] for r in pair.values()) for pair in pairs),
            verified=sum(r["success"] for r in rows),
            **{
                key: sum(r[key] for r in rows)
                for key in (
                    "graded",
                    "submitted",
                    "identified",
                    "cited",
                    "behavioral_passed",
                    "checks",
                    "failures",
                    "consumers_checked",
                    "consumer_regressions",
                )
            },
            max_repair_actions=max(r["actions"] for r in rows),
            repair_action_histogram=dict(Counter(str(r["actions"]) for r in rows)),
        )
    check_counts = [c["checks"] for c in cases]
    return dict(
        layouts=len(cases),
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(check_counts),
            max_checks=max(check_counts),
            check_histogram=dict(Counter(map(str, check_counts))),
        ),
        agents=agents,
        first_failure={k: replay[k] for k in ("seed", "phase", "agent", "member", "reason")}
        if replay
        else None,
    )


def compare(locator, parents, adapters, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Use ascending distinct layout seeds from 27000 through 29999.")
    before = digest([locator, parents, adapters])
    cases, replay = [], None
    for seed in seeds:
        opening, location, search, reason = _locate(seed, locator)
        checks = location[-1]["info"]["group_checks"] if location else 0
        case = dict(
            seed=seed,
            checks=checks,
            export=search["export"] if search else None,
            located=reason is None,
            locator_trace_sha256=digest(location),
            agents={},
        )
        if reason and replay is None:
            replay = _failure(seed, "localization", None, MEMBERS[0], reason, opening, location, [])
        for agent in AGENTS:
            members = case["agents"][agent] = {}
            for member in MEMBERS:
                steps = (
                    [] if reason else _member(seed, member, search, parents[agent], adapters[agent])
                )
                row = members[member] = member_outcome(steps)
                if not row["success"] and replay is None:
                    replay = _failure(
                        seed,
                        "repair",
                        agent,
                        member,
                        _repair_failure(row, steps),
                        opening,
                        location,
                        steps,
                    )
        cases.append(case)
    if digest([locator, parents, adapters]) != before:
        raise ValueError("A frozen input changed during evaluation.")
    return _scores(cases, replay), cases, replay


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="rerun the full comparison and verify the report"
    )
    mode.add_argument("--metadata", type=Path, help="write machine, timing and report fingerprint")
    args = parser.parse_args(argv)
    start = time.perf_counter()
    locator, parents, adapters = released(args.root)
    scores, cases, replay = compare(locator, parents, adapters)
    report = dict(
        format=FORMAT,
        generator_version=GOVERNING_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            manifest_sha256=digest(list(TEST)),
            members=list(MEMBERS),
            agents=list(AGENTS),
            exports_per_layout=EXPORTS,
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            first_failure_order="Ascending seed, locator, level-eight then scale-trained, A/B.",
        ),
        checkpoints=dict(
            locator_sha256=digest(locator),
            agents={
                agent: {
                    **governing_learning._parents(*parents[agent]),
                    "governing_checkpoint_sha256": digest(adapters[agent]),
                }
                for agent in AGENTS
            },
        ),
        scores=scores,
        cases=cases,
        replay=replay,
    )
    fingerprint = governing_study.artifact_file(
        args.root, REPORT, json_line(report) + "\n", args.check
    )
    if args.metadata:
        meta = dict(
            format=FORMAT,
            python=platform.python_version(),
            os=platform.system(),
            machine=platform.machine(),
            device="CPU",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256={REPORT: fingerprint},
        )
        args.metadata.write_text(json.dumps(meta, indent=2) + "\n")
    print(json_line(scores))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
