"""Check checkpoint identity, paired results, and deterministic failure replay selection."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from patchwork_lab import unnamed_grant_study as study

ROOT = Path(__file__).resolve().parents[1]


def test_checkpoint_digest_and_fresh_split(tmp_path):
    assert set(study.load_models(ROOT)) == set(study.AGENTS)
    parent = tmp_path / study.CHECKPOINTS
    parent.mkdir(parents=True)
    (parent / "frozen.json").write_bytes(b'{"agent":"frozen"}')
    with pytest.raises(ValueError, match="differs from the published"):
        study.load_models(tmp_path)
    for seeds in ([], [41063], [42001, 42000], [42000, 42000]):
        with pytest.raises(ValueError, match="fresh seeds"):
            study.compare({}, seeds)


def test_failure_priority_across_agents_and_arms(monkeypatch):
    # The initial success must yield to the earliest failure, including a named-control failure.
    def fake(models, seed, member):
        runs = {}
        for a in study.AGENTS:
            runs[a] = {}
            for arm in study.ARMS:
                failed = seed == 42001 and member == "b" and a == "fresh"
                passed = not failed or arm == "unnamed"
                runs[a][arm] = dict(
                    success=passed,
                    actions=1,
                    steps=[],
                    grade={"regressions": 0, "target_passed": passed, "checks": {}},
                    selected_route="/r",
                    located=True,
                    correct_layer=passed,
                    path="leaf.py",
                    patch="fix" if passed else "",
                    group_checks=int(arm == "unnamed"),
                    endpoint_executions=int(arm == "unnamed"),
                    failure_stage=None if passed else "trace",
                )
        case = SimpleNamespace(
            reported_route="/r",
            fault_path="leaf.py",
            fault_kind="loader" if member == "a" else "exporter",
            topology="test",
        )
        return case, runs

    monkeypatch.setattr(study, "evaluate", fake)
    report, replay = study.compare({}, [42000, 42001, 42002])
    assert (replay["reason"], replay["seed"], replay["member"], replay["agent"], replay["arm"]) == (
        "first_failure",
        42001,
        "b",
        "fresh",
        "named",
    )
    assert report["summary"]["agents"]["fresh"]["paired"] == {
        "both": 2,
        "unnamed_only": 1,
        "named_only": 0,
        "neither": 0,
    }
    assert report["summary"]["agents"]["fresh"]["named"]["failure_stages"] == {"trace": 1}
    _, success = study.compare({}, [42000])
    assert success["reason"] == "first_success" and success["arm"] == "unnamed"


def test_correct_file_with_empty_diff_is_a_replayable_repair_failure(monkeypatch):
    case = study.grant_repo.generate(42100, "a")
    unchanged = case.grade(case.session())
    original = study.grant_localize.rollout

    def drop_edit(model, seed, member, arm):
        ep = original(model, seed, member, arm)
        # Fault was found and traced to its file. A no-op leaves the native failing grade.
        ep.update(
            patch="",
            path=case.fault_path,
            correct_layer=True,
            grade=unchanged,
            success=False,
            failure_stage="repair",
        )
        return ep

    monkeypatch.setattr(study.grant_localize, "rollout", drop_edit)
    _, runs = study.evaluate(study.load_models(ROOT), 42100, "a")
    record = study.outcome(runs["frozen"]["unnamed"])
    assert record["targeted_file"] == case.fault_path and record["patched_file"] is None
    assert record["correct_layer"] and not record["success"] and record["failure_stage"] == "repair"


def test_published_artifacts_record_matched_runs_and_replay():
    report = json.loads((ROOT / study.REPORT).read_bytes())
    replay = json.loads((ROOT / study.REPLAY).read_bytes())
    summary = report["summary"]
    assert summary["pairs"] == 64 and [row["seed"] for row in report["cases"]] == list(study.TEST)
    assert report["design"]["checkpoint_file_sha256"] == study.HASHES
    assert report["design"]["replay_sha256"] == study.digest(study.encode(replay))
    first_failure = None
    for row in report["cases"]:
        for member in study.MEMBERS:
            m = row["members"][member]
            for a in study.AGENTS:
                for arm in study.ARMS:
                    ep = m["agents"][a][arm]
                    assert ep["group_checks"] <= (10 if arm == "unnamed" else 0)
                    assert ep["actions"] <= 24
                    assert ep["located"] == (ep["selected_route"] == m["route"])
                    assert ep["correct_layer"] == (ep["targeted_file"] == m["fault_path"])
                    assert not ep["success"] or ep["patched_file"]
                    if not ep["success"] and first_failure is None:
                        first_failure = (row["seed"], member, a, arm)
                unnamed, named = (m["agents"][a][arm] for arm in study.ARMS)
                if unnamed["located"]:
                    assert unnamed["checks"] == named["checks"]
                    assert unnamed["patched_file"] == named["patched_file"]
                    assert unnamed["actions"] == named["actions"]
    assert (replay["seed"], replay["member"], replay["agent"], replay["arm"]) == (
        first_failure or (study.TEST.start, "a", "frozen", "unnamed")
    )
    assert replay["reason"] == ("first_failure" if first_failure else "first_success")
    recorded = report["cases"][replay["seed"] - study.TEST.start]["members"][replay["member"]]
    for a, arms in replay["episodes"].items():
        for arm, ep in arms.items():
            assert study.outcome(ep) == recorded["agents"][a][arm]
    assert study.summarize(report["cases"]) == summary
    for methods in summary["agents"].values():
        assert sum(methods["paired"].values()) == summary["pairs"]
        for arm in study.ARMS:
            stat = methods[arm]
            assert stat["checks"]["healthy_endpoints"]["total"] == 999 * 128
            assert stat["episodes"] + sum(stat["failure_stages"].values()) == 128
