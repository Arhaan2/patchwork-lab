"""Verify the zero-shot scorecard against released policies and the simulated codebase."""

import hashlib
import json
from pathlib import Path

import pytest

from patchwork_lab import transfer_study as study

ROOT = Path(__file__).resolve().parents[1]


def recorded():
    browser = (ROOT / "site/transfer-data.js").read_text()
    return (
        json.loads((ROOT / "benchmarks/transfer-v1.json").read_bytes()),
        json.loads(browser.removeprefix("globalThis.PATCHWORK_TRANSFER = ").removesuffix(";\n")),
    )


def test_checkpoint_files_and_released_locator_are_authenticated_before_use(tmp_path):
    locator, models, _ = study.frozen_inputs(ROOT)
    assert study.digest(locator) == study.LOCATOR_DIGEST
    assert {k: study.digest(m) for k, m in models.items()} == study.CHECKPOINTS
    orig = ROOT / "benchmarks"
    dest = tmp_path / "benchmarks"
    files = ["membership-v1.json", *[f"transfer-checkpoints/{k}.json" for k in study.AGENTS]]
    for name in files:
        path = dest / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes((orig / name).read_bytes())
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checkpoint"):
        study.frozen_inputs(tmp_path)


def test_episode_grades_and_per_export_bounds_match_the_recorded_scores():
    report, browser = recorded()
    assert report["scores"] == browser["scores"]
    scores, cases = report["scores"], report["cases"]
    assert report["config"]["target_training_episodes"] == 0
    assert [c["seed"] for c in cases] == list(study.TEST)
    assert scores["locator"]["located"] == len(cases)
    assert scores["locator"]["checks"] == sum(c["checks"] for c in cases)
    assert scores["locator"]["exports_verified"] == study.EXPORTS * len(cases)
    for case in cases:
        assert case["located"] and case["checks"] <= study.GROUP_BUDGET
        assert case["bound"]["depth_histogram"] == {"9": 24, "10": 976}
        assert {m["scope"] for m in case["control"]} == {"local", "shared"}
        assert all(
            m["success"] and m["failures"] == m["sibling_regressions"] == 0 for m in case["control"]
        )
    for name in study.AGENTS:
        rows = [e for c in cases for e in c["agents"][name]]
        totals = scores["agents"][name]
        assert totals["episodes"] == 128
        assert totals["verified"] == sum(r["success"] for r in rows)
        assert totals["submitted"] == sum(r["submitted"] for r in rows)
        assert totals["pairs"] == sum(all(m["success"] for m in c["agents"][name]) for c in cases)
        assert {r["policy_key"] for r in rows if r["failure_stage"] == "edit"} == {
            "edit:multiply",
            "edit:divide",
        }
    first = next(
        (c["seed"], agent, m["member"])
        for c in cases
        for agent in study.AGENTS
        for m in c["agents"][agent]
        if not m["success"]
    )
    assert first == tuple(scores["first_failure"][k] for k in ("seed", "agent", "member"))


def test_first_failure_replays_before_the_evaluator_closes_the_session():
    _, browser = recorded()
    replay = browser["replay"]
    assert replay["selection"] == "first_failure"
    env = study.TelemetryEnv()
    initial = env.reset(replay["seed"], member=replay["member"])[0]
    search = replay["localization"]
    assert initial == search["initial"]
    for step in search["checks"]:
        actual = study.transition(env, step["action"])
        assert actual["observation"] == step["observation"]
        assert actual["observation"]["data"]["candidates"] == step["retained_exports"]
    assert study.transition(env, search["selected"]["action"]) == search["selected"]
    episode = replay["episode"]
    assert episode["initial"] == search["selected"]["observation"]
    assert episode["route"] == [s["action"]["component"] for s in episode["trace"]]
    for step in episode["trace"]:
        assert step["action"]["type"] == "inspect"
        assert study.transition(env, step["action"]) == {
            k: v for k, v in step.items() if k != "decision"
        }
    assert episode["evaluator_stop"]["action"]["type"] == "abstain"
    assert study.transition(env, episode["evaluator_stop"]["action"]) == episode["evaluator_stop"]
    assert episode["edit"] is None and not episode["submitted"]
    assert episode["grade"]["failures"] > 0
    assert episode["grade"]["evidence_complete"] and episode["scope"] == replay["control"]["scope"]
    assert replay["control"]["success"] and replay["control"]["grade"]["failures"] == 0
    assert replay["control"]["trace"][-1]["action"]["type"] == "submit"
    for filename, checksum in json.loads((ROOT / "benchmarks/transfer-run.json").read_bytes())[
        "artifact_sha256"
    ].items():
        assert hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() == checksum


def test_successful_policies_leave_the_first_failure_replay_empty(monkeypatch):
    locator, models, _ = study.frozen_inputs(ROOT)

    def supported(env, opening, model):
        result = study.reference_repair(env, opening)
        return {**result, "submitted": True, "failure_stage": None}

    monkeypatch.setattr(study, "frozen_repair", supported)
    scores, _, replay = study.compare(models, locator, seeds=study.TEST[:1])
    assert replay is scores["first_failure"] is None
    assert all(row["pairs"] == 1 for row in scores["agents"].values())
    with pytest.raises(ValueError, match="fresh transfer"):
        study.compare(models, locator, seeds=[18000])
