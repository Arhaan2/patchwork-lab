"""Exercise the public contract, bounded policy fitting and paired evaluation records."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from patchwork_lab import grant_choice as choice
from patchwork_lab import grant_choice_study as study
from patchwork_lab import grant_localize, grant_repo, unnamed_grant_study

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("position", "winner"), [(0, 8), (392, 2)])
def test_measured_feedback_changes_fitted_policy(monkeypatch, position, winner):
    routes = tuple(f"/reports/export-{i:05}" for i in range(1000))
    eligible = routes[::2] + routes[1:41:2]
    target = sorted(eligible)[position]
    invocations = []

    def run_group(group):
        invocations.extend(group)
        return target in group

    case = SimpleNamespace(
        routes=routes, partner_routes=eligible, reported_route=target, audit_exports=run_group
    )
    monkeypatch.setattr(choice.grant_repo, "generate", lambda *args, **kwargs: case)
    fitted = choice.train([choice.TRAIN.start])
    assert fitted["denominator"] == winner
    assert len(invocations) == sum(s["endpoint_executions"] for s in fitted["candidates"])
    assert set(invocations) <= set(eligible)
    assert all(s["located"] == 2 for s in fitted["candidates"])
    with pytest.raises(ValueError):
        choice.train([study.TEST.start])


def test_all_eligible_targets_reachable_and_records_match_true_groups(tmp_path):
    case = grant_repo.generate(44000, "a")
    case.materialize(tmp_path, include_manifest=True)
    manifest = json.loads((tmp_path / "export-contracts.json").read_text())["partner_routes"]
    assert sorted(manifest) == list(case.partner_routes)
    assert 1 < len(manifest) < len(case.routes)
    model = choice.load_model(ROOT)
    for target in manifest:
        groups = []

        def execute(group, groups=groups, target=target):
            groups.append(group)
            return target in group

        audit = grant_localize.GroupAudit(case.routes, execute, budget=10, partner_routes=manifest)
        recorded = []
        choice.search(audit, "learned", model["denominator"], recording=recorded)
        assert audit.selected == target and 0 < len(recorded) == len(groups) <= 10
        assert [g["members"] for g in recorded] == [list(g) for g in groups]
    assert choice.certify(case, "learned", model, 10) == {
        "positions": len(manifest),
        "max_checks": 10,
    }
    with pytest.raises(ValueError):
        choice.split_size(1025, 10, 4)


def test_recorded_source_repair_and_eligibility_cost_are_matched():
    a = "frozen"
    repair = unnamed_grant_study.load_models(ROOT)[a]
    locator = choice.load_model(ROOT)
    runs = [choice.episode(repair, 44000, "a", arm, locator) for arm in choice.ARMS]
    for ep in runs:
        assert ep["success"] and ep["patch"] == runs[0]["patch"]
        assert ep["selected_route"] == runs[0]["selected_route"]
        assert ep["steps"] == runs[0]["steps"] and ep["grade"] == runs[0]["grade"]
        assert sum(len(g["members"]) for g in ep["group_steps"]) == ep["endpoint_executions"]
    assert [ep["manifest_reads"] for ep in runs] == [0, 1, 1]
    assert runs[1]["group_steps"][0]["members"] != runs[2]["group_steps"][0]["members"]


def test_recorded_pair_differences_and_failure_replay():
    report = json.loads((ROOT / study.REPORT).read_text())
    replay = json.loads((ROOT / study.REPLAY).read_text())
    model = choice.load_model(ROOT)
    assert [r["seed"] for r in report["cases"]] == list(study.TEST)
    assert set(model["seeds"]).isdisjoint(study.TEST)
    assert report["summary"] == study.summarize(report["cases"], model)
    assert report["design"]["replay_sha256"] == study.digest(study.encode(replay))
    assert report["design"]["locator_file_sha256"] == study.digest(
        (ROOT / choice.CHECKPOINT).read_text()
    )
    for a in study.AGENTS:
        stats = report["summary"]["agents"][a]
        for b in ("halving", "manifest"):
            assert (
                stats["savings"][b]["total"]
                == stats[b]["endpoint_executions"] - stats["learned"]["endpoint_executions"]
            )
            assert (
                sum(stats["savings"][b][k] for k in ("pairs_saved", "pairs_tied", "pairs_costlier"))
                == 64
            )
    assert replay["reason"] == "first_group_difference" and replay["seed"] == study.TEST.start
    groups = replay["episodes"]["frozen"]
    n = replay["group_number"] - 1
    assert (
        groups["manifest"]["group_steps"][n]["members"]
        != groups["learned"]["group_steps"][n]["members"]
    )
    case = SimpleNamespace(fault_kind="loader", topology="test")
    runs = replay["episodes"]
    runs["fresh"]["manifest"]["success"] = False
    picked = study._select(replay, 44007, "b", case, runs)
    assert (picked["reason"], picked["agent"], picked["arm"]) == (
        "first_failure",
        "fresh",
        "manifest",
    )
