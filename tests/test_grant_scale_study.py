"""Check scaled native endpoints, checkpoint provenance, coverage and recorded grades."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from patchwork_lab import grant_choice, grant_repo
from patchwork_lab import grant_scale_study as study

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("size", (1000, 4000))
def test_materialized_repository_and_manifest_are_callable(tmp_path, size):
    case = grant_repo.generate(45000, "a", endpoint_count=size)
    assert (
        study.main(["materialize", "--endpoint-count", str(size), "--output", str(tmp_path)]) == 0
    )
    routes = subprocess.check_output([sys.executable, "run.py", "--list"], cwd=tmp_path, text=True)
    assert tuple(routes.splitlines()) == case.routes
    assert len(case.routes) == size
    assert (
        tuple(json.loads((tmp_path / "export-contracts.json").read_bytes())["partner_routes"])
        == case.partner_routes
    )
    assert len(case.partner_routes) < len(case.routes)
    assert case.reported_route in case.partner_routes
    result = subprocess.check_output([sys.executable, "run.py", case.reported_route], cwd=tmp_path)
    assert json.loads(result) == ["own"]


def test_frozen_transfer_checkpoint_and_generation_constraints(tmp_path):
    assert study.load_locator(ROOT)["pairs"] == 64
    file = tmp_path / grant_choice.CHECKPOINT
    file.parent.mkdir()
    file.write_bytes((ROOT / grant_choice.CHECKPOINT).read_bytes() + b" ")
    with pytest.raises(ValueError, match="frozen"):
        study.load_locator(tmp_path)
    for size in (0, -25, 4001):
        with pytest.raises(ValueError, match="multiple"):
            grant_repo.generate(45000, "a", endpoint_count=size)


def test_scale_reports_all_positions_grades_and_first_actual_replay():
    report = json.loads((ROOT / study.REPORT).read_bytes())
    replay = json.loads((ROOT / study.REPLAY).read_bytes())
    summary = report["summary"]
    assert summary["transfer"]["checkpoint_sha256"] == study.LOCATOR_SHA256
    assert report["design"]["replay_sha256"] == study.pilot.digest(study.pilot.encode(replay))
    assert [row["seed"] for row in report["cases"]] == list(study.TEST)
    first_failure = None
    for row in report["cases"]:
        assert row["bound"]["unnamed"] == {"positions": 4000, "max_checks": 12}
        assert row["bound"]["manifest"]["positions"] == row["bound"]["learned"]["positions"]
        assert 0 < row["bound"]["manifest"]["positions"] < 4000
        for arm in ("manifest", "learned"):
            assert row["bound"][arm]["max_checks"] <= 12
        for member in study.MEMBERS:
            m = row["members"][member]
            for agent in study.AGENTS:
                for arm in study.ARMS:
                    ep = m["agents"][agent][arm]
                    assert ep["located"] == (ep["selected_route"] == m["route"])
                    assert ep["correct_layer"] == (ep["targeted_file"] == m["fault_path"])
                    assert ep["group_checks"] <= (0 if arm == "named" else 12)
                    assert ep["checks"]["healthy_endpoints"]["total"] == 3999
                    assert ep["actions"] <= 24
                    assert ep["manifest_reads"] == int(arm in ("manifest", "learned"))
                    if not ep["success"] and first_failure is None:
                        first_failure = row["seed"], member, agent, arm
    assert {k: v for k, v in summary.items() if k != "transfer"} == study.summarize(report["cases"])
    assert (replay["seed"], replay["member"], replay["agent"], replay["arm"]) == (
        first_failure or (study.TEST.start, "a", "frozen", "unnamed")
    )
    assert replay["reason"] == ("first_failure" if first_failure else "first_success")
    case = report["cases"][replay["seed"] - study.TEST.start]["members"][replay["member"]]
    for agent in study.AGENTS:
        for arm in study.ARMS:
            ep = replay["episodes"][agent][arm]
            assert {**study.pilot.outcome(ep), "manifest_reads": ep["manifest_reads"]} == case[
                "agents"
            ][agent][arm]
