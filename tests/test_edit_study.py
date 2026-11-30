"""Check paired telemetry and retention outcomes, adapter identity, and the failure replay."""

import hashlib
import json
from pathlib import Path

import pytest

from patchwork_lab import edit_study as study
from patchwork_lab.localization_study import transition

ROOT = Path(__file__).resolve().parents[1]


def published():
    report = json.loads((ROOT / "benchmarks/edit-v1.json").read_bytes())
    browser = (ROOT / "site/edit-data.js").read_text()
    return report, json.loads(
        browser.removeprefix("globalThis.PATCHWORK_EDIT = ").removesuffix(";\n")
    )


def released():
    locator, models, _ = study.transfer_study.frozen_inputs(ROOT)
    adapters = {
        k: json.loads((ROOT / f"benchmarks/edit-checkpoints/{k}.json").read_bytes())
        for k in study.AGENTS
    }
    return models, adapters, locator


def test_study_artifacts_retain_distinct_splits_and_sealed_checkpoints():
    report, browser = published()
    models, adapters, locator = released()
    seals = study.frozen_fingerprints(models, adapters, locator)
    assert all(report["agents"][agent]["adapter_sha256"] == seal for agent, seal in seals.items())
    assert report["scores"] == browser["scores"]
    meta = json.loads((ROOT / "benchmarks/edit-run.json").read_bytes())
    for filename, fingerprint in meta["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() == fingerprint
    splits = [set(study.telemetry_edit.TRAIN), *(set(s) for s in study.TEST.values())]
    assert sum(map(len, splits)) == len(set.union(*splits))
    for agent, updated in adapters.items():
        assert report["training"][agent] == updated["training"]
        assert updated["training"]["manifest_sha256"] == study.digest(
            list(study.telemetry_edit.TRAIN)
        )
        assert updated["base_checkpoint_sha256"] == study.digest(models[agent])
        assert updated["locator_sha256"] == study.digest(locator)


def test_retention_is_case_matched_and_totals_include_every_native_grade():
    report, _ = published()
    failures = []
    for domain, seeds in study.TEST.items():
        cases = report["cases"][domain]
        assert [c["seed"] for c in cases] == list(seeds)
        assert all(c["bound"]["exports_verified"] == 1000 and c["located"] for c in cases)
        scores = report["scores"]["domains"][domain]
        assert scores["locator"]["checks"] == sum(c["checks"] for c in cases)
        for agent in study.AGENTS:
            rows = [r for c in cases for r in c["agents"][agent]]
            assert len(rows) == 128
            totals = scores["agents"][agent]
            if domain == "retention":
                assert totals["matched_trajectories"] == totals["matched_grades"] == len(rows)
                assert all(
                    r["baseline"]["transcript_sha256"] == r["updated"]["transcript_sha256"]
                    and r["same_trajectory"]
                    and r["same_grade"]
                    for r in rows
                )
            for arm in study.ARMS:
                grades = [r[arm] for r in rows]
                assert totals[arm]["verified"] == sum(g["success"] for g in grades)
                assert totals[arm]["behavioral_failures"] == sum(g["failures"] for g in grades)
                assert totals[arm]["consumer_regressions"] == sum(
                    g["sibling_regressions"] for g in grades
                )
                assert totals[arm]["pairs"] == sum(
                    all(r[arm]["success"] for r in c["agents"][agent]) for c in cases
                )
        failures.extend(
            dict(domain=domain, seed=case["seed"], agent=agent, member=member["member"], arm=arm)
            for case in cases
            for agent in study.AGENTS
            for member in case["agents"][agent]
            for arm in study.ARMS
            if not member[arm]["success"]
        )
    assert report["scores"]["first_failure"] == next(iter(failures), None)
    assert report["scores"]["first_updated_failure"] == next(
        (f for f in failures if f["arm"] == "updated"), None
    )


def test_saved_failure_and_matched_counterpart_replay_via_public_transitions():
    report, browser = published()
    replay = browser["replay"]
    assert all(replay[k] == v for k, v in report["scores"]["first_failure"].items())
    search = replay["localization"]
    for arm, recorded in replay["episodes"].items():
        env = study.ENV[replay["domain"]]()
        assert env.reset(replay["seed"], member=replay["member"])[0] == search["initial"]
        for check in search["checks"]:
            assert transition(env, check["action"])["observation"] == check["observation"]
        assert transition(env, search["selected"]["action"]) == search["selected"]
        assert recorded["initial"] == search["selected"]["observation"]
        for step in recorded["trace"]:
            assert transition(env, step["action"]) == {
                k: v for k, v in step.items() if k != "decision"
            }
        if stop := recorded["evaluator_stop"]:
            assert not recorded["submitted"] and stop["action"]["type"] == "abstain"
            assert transition(env, stop["action"]) == stop
        terminal = stop or recorded["trace"][-1]
        assert terminal["observation"]["data"] == recorded["grade"]
        assert terminal["info"]["success"] == recorded["success"]
        expected = next(
            r[arm]
            for r in replay["pair"]["agents"][replay["agent"]]
            if r["member"] == replay["member"]
        )
        assert expected["transcript_sha256"] == study.digest(recorded)


def test_no_failure_and_first_updated_failure_are_measured_from_real_results(monkeypatch):
    models, adapters, locator = released()
    # An already adapted control removes the prior baseline failure from this small comparison.
    frozen_repair = study.transfer_study.frozen_repair

    def supported(env, opening, model):
        adapter = next(
            a for a in adapters.values() if a["base_checkpoint_sha256"] == study.digest(model)
        )
        return study.telemetry_edit.repair(env, opening, model, adapter)

    monkeypatch.setattr(study.transfer_study, "frozen_repair", supported)
    sample = {k: s[:1] for k, s in study.TEST.items()}
    scores, _, replay = study.compare(models, adapters, locator, sample)
    assert scores["first_updated_failure"] is scores["first_failure"] is replay is None
    monkeypatch.setattr(study.transfer_study, "frozen_repair", frozen_repair)
    # Reverse the learned rows to check detection of faulty updated grades as well.
    bad = {
        k: {**a, "rows": {row: list(reversed(cells)) for row, cells in a["rows"].items()}}
        for k, a in adapters.items()
    }
    scores, _, replay = study.compare(models, bad, locator, sample)
    assert replay["arm"] == "baseline" and scores["first_updated_failure"] == {
        **scores["first_failure"],
        "arm": "updated",
    }
    with pytest.raises(ValueError, match="fresh telemetry"):
        study.compare(models, adapters, locator, {**sample, "telemetry": [19000]})
