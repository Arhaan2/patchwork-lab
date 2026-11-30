"""Check matched cohorts, independently counted export results, and first-failure selection."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import tenant_study as study
from patchwork_lab.localization_study import handoff
from patchwork_lab.tenant_env import TenantEnv
from patchwork_lab.tenant_policy import TenantInvestigator

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def released():
    locator, models, _ = study.frozen_inputs(ROOT)
    return locator, models


def test_pilot_artifacts_measured_at_native_budget(released):
    result = json.loads((ROOT / study.REPORT).read_bytes())
    replay = json.loads((ROOT / study.REPLAY).read_bytes())
    metadata = json.loads((ROOT / "benchmarks/tenant-isolation-run.json").read_bytes())
    assert result["replay_sha256"] == study.digest(replay) and replay["replayed"]
    for path, expected in metadata["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected
    locator, models = released
    assert result["checkpoints"]["locator_sha256"] == study.digest(locator)
    assert result["checkpoints"]["agents"] == {a: study.digest(m) for a, m in models.items()}
    cases = result["cases"]
    assert [c["seed"] for c in cases] == list(range(36000, 36064))
    assert result["config"]["tenant_training_episodes"] == 0
    assert all(c["checks"] <= 10 for c in cases)
    for name, score in result["scores"]["agents"].items():
        pairs = [c["agents"][name] for c in cases]
        assert score["pairs"] == sum(all(r["success"] for r in p.values()) for p in pairs)
        rows = [r for p in pairs for r in p.values()]
        assert len(rows) == score["episodes"] == 128
        assert score["verified"] == sum(r["success"] for r in rows)
        assert all(r["actions"] <= 10 for r in rows)
        for row in rows:
            if row["success"]:
                assert row["actions"] == row["inspection_count"] + 1 == 9
                assert row["scope_correct"] and row["cited"] and row["evidence_complete"]
                assert row["authorized_expected"] == row["authorized_retained"] > 0
                assert (
                    row["foreign_before"] > row["foreign_after"] == row["consumer_regressions"] == 0
                )
        for k in ("authorized_retained", "authorized_expected", "foreign_before", "foreign_after"):
            assert score[k] == sum(r[k] for r in rows)
    study.verify_replay(replay)
    sample = next(c for c in cases if c["seed"] == replay["seed"])
    for agent, pair in replay["agents"].items():
        for m, ep in pair.items():
            assert sample["agents"][agent][m] == study._outcome(ep["steps"])


@pytest.mark.parametrize("fault", ["wrong_scope_local", "wrong_scope_shared", "exclude_all"])
def test_later_defective_patch_replays_the_first_member_and_preserves_peer(
    released, monkeypatch, fault
):
    # The only input to fault injection is public evidence on the second layout.
    seeds = [study.TEST.start, study.TEST.start + 1]
    _, _, search, miss = study._locate(seeds[1], released[0])
    assert not miss
    _, report = handoff(seeds[1], "a", search, env_type=TenantEnv)
    target = report["data"]["component"]
    original = TenantInvestigator.patch

    def altered(self, report, binding, consumer):
        scope, edit = original(self, report, binding, consumer)
        if report["component"] == target:
            if fault == "wrong_scope_local" and scope == "shared":
                scope = "local"
            elif fault == "wrong_scope_shared" and scope == "local":
                scope = "shared"
            elif fault == "exclude_all" and scope == "local":
                edit = {**edit, "edit": "exclude_all"}
        return scope, edit

    monkeypatch.setattr(TenantInvestigator, "patch", altered)
    scores, cases, replay = study.compare(*released, seeds=seeds)
    failed = scores["first_failure"]
    assert failed["seed"] == seeds[1] and failed["agent"] == "frozen"
    assert replay["selection"] == "first_failure" and replay["replayed"]
    assert all(replay[k] == v for k, v in failed.items())
    assert scores["paired_repairs"] == dict(both=1, neither=1, frozen_only=0, fresh_only=0)
    member = failed["member"]
    peer = "b" if member == "a" else "a"
    for agent in study.AGENTS:
        episode = replay["agents"][agent][member]
        row = cases[-1]["agents"][agent][member]
        assert not episode["passed"] and row["cited"] and row["evidence_complete"]
        assert replay["agents"][agent][peer]["passed"]
        if fault == "wrong_scope_local":
            assert row["foreign_after"] > 0 and row["authorized_missing"] == 0
        else:
            assert row["foreign_after"] == 0 and row["authorized_missing"] > 0
            assert row["consumer_regressions"] == int(fault == "wrong_scope_shared")
    study.verify_replay(replay)
    altered_replay = deepcopy(replay)
    altered_replay["agents"]["frozen"][member]["grade"]["verifications"][0]["after"].append(
        "unrecorded-output"
    )
    with pytest.raises(ValueError, match="differs"):
        study.verify_replay(altered_replay)


def test_pair_order_and_epoch_are_fixed(released):
    for seeds in ([], [36001, 36000], [36000, 36000], [33000], [36065]):
        with pytest.raises(ValueError, match="distinct ascending"):
            study.compare(*released, seeds=seeds)
