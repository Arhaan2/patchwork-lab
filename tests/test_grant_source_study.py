"""Verify pairing, artifact provenance, and replay selection in the source pilot."""

import json
from types import SimpleNamespace

import pytest

from patchwork_lab import grant_source_study as study


def episode(passed):
    return {
        "success": passed,
        "actions": 2 if passed else 3,
        "steps": [{"action": "read", "detail": "public module"}],
        "grade": {
            "passed": passed,
            "target_passed": passed,
            "regressions": 0,
            "checks": {"approved partner": {"passed": int(passed), "total": 1}},
        },
    }


def test_failure_selection_and_paired_counts(monkeypatch):
    def member_run(models, seed, member):
        case = SimpleNamespace(
            fault_kind="loader" if member == "a" else "exporter",
            topology="same",
            report="A partner row is missing.",
        )
        runs = {
            agent: {
                arm: episode((seed, member, agent, arm) != (42, "b", "fresh", "blind"))
                for arm in study.ARMS
            }
            for agent in study.AGENTS
        }
        return case, runs

    monkeypatch.setattr(study, "run_member", member_run)
    report, selected = study.compare({}, [41, 42, 43])
    assert (
        selected["reason"],
        selected["seed"],
        selected["member"],
        selected["agent"],
        selected["arm"],
    ) == ("first_failure", 42, "b", "fresh", "blind")
    fresh = report["summary"]["agents"]["fresh"]
    assert fresh["paired"] == {"both": 2, "hint_only": 1, "blind_only": 0, "neither": 0}
    assert (fresh["blind"]["pairs"], fresh["blind"]["episodes"]) == (2, 5)
    _, selected = study.compare({}, [41])
    assert selected["reason"] == "first_success" and selected["seed"] == 41
    for bad in ([], list(study.TRAIN), [1, 1], [42, 41]):
        with pytest.raises(ValueError):
            study.compare({}, bad)


def test_released_replay_is_the_recorded_outcome_and_in_predeclared_order():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    report = json.loads((root / study.REPORT).read_bytes())
    replay = json.loads((root / study.REPLAY).read_bytes())
    assert report["design"]["replay_sha256"] == study.digest(study.encode(replay))
    assert [row["seed"] for row in report["cases"]] == list(study.TEST)
    assert len(study.TEST) == len(study.TRAIN) == 64
    assert set(study.TEST).isdisjoint(study.TRAIN)
    first_failure = None
    topologies = set()
    for row in report["cases"]:
        a, b = (row["members"][m] for m in study.MEMBERS)
        assert a["topology"] == b["topology"]
        topologies.add(a["topology"])
        assert {a["fault_kind"], b["fault_kind"]} == {"loader", "exporter"}
        for member in study.MEMBERS:
            for agent in study.AGENTS:
                for arm in study.ARMS:
                    result = row["members"][member]["agents"][agent][arm]
                    assert 0 < result["actions"] <= study.BUDGET
                    if first_failure is None and not result["success"]:
                        first_failure = (row["seed"], member, agent, arm)
    assert len(topologies) >= 2
    assert (replay["seed"], replay["member"], replay["agent"], replay["arm"]) == (
        first_failure or (study.TEST.start, "a", "frozen", "blind")
    )
    assert replay["reason"] == ("first_failure" if first_failure else "first_success")
    scored = report["cases"][replay["seed"] - study.TEST.start]["members"][replay["member"]]
    for agent in study.AGENTS:
        for arm in study.ARMS:
            assert study.outcome(replay["episodes"][agent][arm]) == scored["agents"][agent][arm]
