"""Check paired grant exposure, measured filter comparisons, and native replay integrity."""

import hashlib
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import filter_study as study

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def policies():
    locator, models, _ = study.frozen_inputs(ROOT)
    writers = {
        a: json.loads((ROOT / study.CHECKPOINT_DIR / f"{a}.json").read_bytes())
        for a in study.AGENTS
    }
    return locator, models, writers


def test_released_results_cover_both_grants_and_each_scope_independently(policies):
    report = json.loads((ROOT / study.REPORT).read_bytes())
    metadata = json.loads((ROOT / "benchmarks/filter-writing-run.json").read_bytes())
    for name, sha in metadata["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == sha
    assert report["checkpoints"]["locator_sha256"] == study.digest(policies[0])
    assert report["config"]["test_manifest_sha256"] == study.digest(list(study.TEST))
    assert report["baseline_pretraining"]["episodes"] == len(study.TEST) * 4
    assert len(set(study.TEST)) == 64 and set(study.TEST).isdisjoint(study.filter_learning.TRAIN)
    cases = report["cases"]
    assert [c["seed"] for c in cases] == list(study.TEST)
    for agent in study.AGENTS:
        writer = policies[2][agent]
        assert writer["base_checkpoint_sha256"] == study.digest(policies[1][agent])
        assert report["checkpoints"]["writers"][agent] == study.digest(writer)
        assert writer["training"]["manifest_sha256"] == study.digest(
            list(study.filter_learning.TRAIN)
        )
        totals = report["scores"]["agents"][agent]
        assert (
            report["scores"]["paired_repairs"][agent]["written_only"] == totals["written"]["pairs"]
        )
        for arm in study.ARMS:
            pairs = [c["agents"][agent] for c in cases]
            rows = [p[m][arm] for p in pairs for m in study.MEMBERS]
            assert all(r["expected_scope"] in ("shared", "local") for r in rows)
            exposure = Counter((r["expected_scope"], r["target_partner_granted"]) for r in rows)
            assert len(exposure) == 4 and set(exposure.values()) == {32}
            assert all(
                p["a"][arm]["expected_scope"] == p["b"][arm]["expected_scope"]
                and p["a"][arm]["target_partner_granted"] != p["b"][arm]["target_partner_granted"]
                for p in pairs
            )
            score = totals[arm]
            assert score["episodes"] == len(rows) == 128
            assert score["pairs"] == sum(
                all(p[m][arm]["success"] for m in study.MEMBERS) for p in pairs
            )
            assert all(
                r["inspection_count"] == 8 and r["actions"] == 9 and r["cited"] for r in rows
            )
            assert score["target"] == {
                k: sum(row["target"][k] for row in rows) for k in study.TARGET_COUNTS
            }
            target = score["target"]
            assert target["own_total"] == target["own_kept"] > 0
            assert target["unrelated_total"] == target["unrelated_excluded"] > 0
            assert target["partner_ungranted"] == target["partner_excluded"] > 0
            assert target["partner_granted"] > 0 and score["consumer_regressions"] == 0
            if arm == "written":
                assert target["partner_kept"] == target["partner_granted"] and score["pairs"] == 64
            else:
                assert (
                    target["partner_kept"] == 0 and score["verified"] == 64 and score["pairs"] == 0
                )


def test_replay_partner_witness_is_on_the_patched_target_for_all_eight_runs():
    report = json.loads((ROOT / study.REPORT).read_bytes())
    replay = json.loads((ROOT / study.REPLAY).read_bytes())
    assert report["replay_sha256"] == study.digest(replay) and replay["replayed"]
    study.verify_replay(replay)
    w = replay["witness"]
    for agent, members in replay["agents"].items():
        for m, pair in members.items():
            for arm, ep in pair.items():
                grade = ep["grade"]
                target = next(
                    r
                    for r in grade["verifications"]
                    if r["consumer"] == "target" and r["batch"] == w["batch"]
                )
                assert w["record"] in target["before"]
                assert (w["record"] in target["expected"]) == (m == w["granted_member"])
                assert (w["record"] in target["after"]) == (
                    arm == "written" and m == w["granted_member"]
                )
                assert grade["source_after"] and ep["steps"][-1]["action"]["component"]
                row = report["cases"][replay["seed"] - study.TEST.start]["agents"][agent][m][arm]
                assert row == study._outcome(ep["steps"], arm)
                if arm == "written":
                    assert (
                        row["source_sha256"]
                        == hashlib.sha256(grade["source_after"].encode()).hexdigest()
                    )
    forged = deepcopy(replay)
    forged["witness"]["record"] = "unrecorded"
    with pytest.raises(ValueError, match="selected partner record"):
        study.verify_replay(forged)


@pytest.mark.parametrize(
    "source,invalid",
    [
        ("def include(owner, requester, grants):\n    return True\n", False),
        ("def include(owner, requester, grants):\n    return\n", True),
    ],
)
def test_first_written_failure_can_be_selected_and_replayed(policies, monkeypatch, source, invalid):
    seeds = [39001]  # Member A has no partner grant, so its supplied filter passes.
    seals = study.before_training(*policies[:2], seeds)
    monkeypatch.setattr(study.filter_learning, "write_source", lambda original, expression: source)
    scores, _, replay = study.compare(*policies, seals, seeds)
    failure = scores["first_failure"]
    assert (failure["seed"], failure["agent"], failure["member"], failure["arm"]) == (
        39001,
        "frozen",
        "a",
        "written",
    )
    assert all(replay[k] == v for k, v in failure.items())
    ep = replay["agents"]["frozen"]["a"]["written"]
    assert not ep["passed"] and ep["grade"]["source_valid"] is not invalid
    assert ep["grade"]["source_after"] == source
    assert replay["agents"]["frozen"]["a"]["supplied"]["passed"]
    assert scores["agents"]["frozen"]["written"]["target"]["partner_excluded"] == 0
    study.verify_replay(replay)


def test_baseline_seal_and_fresh_split_are_enforced(policies):
    seeds = [study.TEST.start]
    seals = study.before_training(*policies[:2], seeds)
    seals[seeds[0]]["agents"]["fresh"]["b"] = "stale"
    with pytest.raises(ValueError, match="pretraining"):
        study.compare(*policies, seals, seeds)
    for invalid in ([], [38000], [39000, 39000], [39001, 39000]):
        with pytest.raises(ValueError, match="held-out"):
            study.before_training(*policies[:2], invalid)
