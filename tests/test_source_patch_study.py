"""Paired source and numeric repairs, canonical artifacts, and native failure replays."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import source_learning
from patchwork_lab import source_patch_study as study
from patchwork_lab.scale_study import digest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def released():
    locator, parents, governing = study.scaled.released(ROOT)
    writers = {
        agent: json.loads((ROOT / study.CHECKPOINT_DIR / f"{agent}.json").read_bytes())
        for agent in study.AGENTS
    }
    return locator, parents, governing, writers


def test_canonical_source_comparison_and_public_replay(released):
    report = json.loads((ROOT / study.REPORT).read_bytes())
    replay = json.loads((ROOT / study.REPLAY).read_bytes())
    metadata = json.loads((ROOT / "benchmarks/source-patch-run.json").read_bytes())
    assert report["replay_sha256"] == digest(replay)
    for path, sha in metadata["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == sha
    assert list(study.TEST) == [case["seed"] for case in report["cases"]]
    assert len(study.TEST) == 64 and set(study.TEST).isdisjoint(source_learning.TRAIN)
    assert set(study.TEST).isdisjoint(study.scaled.TEST)
    assert report["baseline_pretraining"]["episodes"] == 256
    assert report["config"]["exports_per_layout"] == 1000
    assert report["scores"]["locator"]["max_checks"] <= 10
    for agent in study.AGENTS:
        rows = [case["agents"][agent] for case in report["cases"]]
        writer = released[-1][agent]
        assert report["checkpoints"]["agents"][agent]["writer_checkpoint_sha256"] == digest(writer)
        assert writer["training"]["episodes"] == 128
        for arm in study.ARMS:
            summary = report["scores"]["agents"][agent][arm]
            assert summary["episodes"] == 128
            assert summary["pairs"] == sum(
                all(p[m][arm]["success"] for m in study.MEMBERS) for p in rows
            )
            for pair in rows:
                for member in study.MEMBERS:
                    evidence = pair[member]
                    row = evidence[arm]
                    assert row["actions"] <= 10
                    if row["graded"]:
                        assert evidence["inspection_count"] == 9
                        assert row["checks"] == 36 and row["consumers_checked"] == 2
                        assert bool(row["source_sha256"]) == (arm == "source")
                        assert row["scope"] in {"shared", "local"}
        assert sum(report["scores"]["paired_repairs"][agent].values()) == len(study.TEST)
    study.verify_replay(replay)
    assert replay["replayed"] and replay["selection"] == report["replay_selection"]
    for arms in replay["members"].values():
        assert arms["numeric"]["steps"][:-1] == arms["source"]["steps"][:-1]
        if arms["source"]["steps"] and arms["source"]["grade"].get("source_valid"):
            assert arms["source"]["steps"][-1]["action"]["source"] == arms["source"]["source_after"]
            assert (
                arms["source"]["grade"]["checked_inputs"]
                == arms["numeric"]["grade"]["checked_inputs"]
            )
            assert arms["numeric"]["steps"][-1]["action"]["edit"] == "factor"


@pytest.mark.parametrize(
    ("program", "invalid", "runtime"),
    [
        ("def convert(reading):\n    return reading // 17\n", False, False),
        ("def convert(reading):\n    return (\n", True, False),
        ("def convert(reading):\n    return reading // 0\n", False, True),
    ],
)
def test_later_source_failure_replaces_earlier_success_and_replays_matched_controls(
    released, monkeypatch, program, invalid, runtime
):
    seeds = [study.TEST.start, study.TEST.start + 1]
    seals = study.before_training(*released[:3], seeds)
    report = json.loads((ROOT / study.REPORT).read_bytes())
    contract = report["cases"][1]["agents"]["frozen"]["b"]["numeric"]["expected_contract"]
    original_edit = source_learning.SourceInvestigator.select_edit

    def emit_changed_code(self):
        edit = original_edit(self)
        if self.governing_decision["component"] == contract:
            edit["source"] = program
        return edit

    monkeypatch.setattr(source_learning.SourceInvestigator, "select_edit", emit_changed_code)
    scores, cases, replay = study.compare(*released, seals, seeds)
    failed = scores["first_failure"]
    assert (failed["seed"], failed["agent"], failed["member"], failed["arm"]) == (
        seeds[1],
        "frozen",
        "b",
        "source",
    )
    assert replay["selection"] == "first_failure" and replay["replayed"]
    assert all(replay[k] == v for k, v in failed.items())
    for agent in study.AGENTS:
        assert scores["paired_repairs"][agent] == dict(
            both=1, numeric_only=1, source_only=0, neither=0
        )
        row = cases[1]["agents"][agent]["b"]["source"]
        assert not row["success"] and row["cited"] and row["failures"] > 0
        assert row["invalid_source"] is invalid and row["runtime_error"] is runtime
        assert bool(row["execution_errors"]) == (invalid or runtime)
        assert scores["agents"][agent]["source"]["pairs"] == 1
    arms = replay["members"]["b"]
    assert arms["numeric"]["passed"] and not arms["source"]["passed"]
    assert arms["source"]["source_after"] == program and arms["source"]["diff"]
    assert all(v["passed"] for v in replay["members"]["a"].values())
    study.verify_replay(replay)
    forged = deepcopy(replay)
    forged["members"]["b"]["source"]["diff"] = "fabricated patch"
    with pytest.raises(ValueError, match="diff"):
        study.verify_replay(forged)


def test_changed_frozen_baseline_is_rejected(released):
    seeds = [study.TEST.start]
    seals = study.before_training(*released[:3], seeds)
    seals[seeds[0]]["agents"]["frozen"]["b"] = "changed"
    with pytest.raises(ValueError, match="baseline changed"):
        study.compare(*released, seals, seeds)
