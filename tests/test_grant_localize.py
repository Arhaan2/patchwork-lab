"""Verify batch measurements, independent endpoint selection, and preserved source grading."""

import json
from pathlib import Path

import pytest

from patchwork_lab import grant_localize as study
from patchwork_lab import grant_policy, grant_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def model():
    return json.loads((ROOT / "benchmarks/grant-source-checkpoints/frozen.json").read_text())


def test_group_executes_every_route_and_detects_actual_behavior(monkeypatch):
    case = grant_repo.generate(41998, "b")
    failing = case.reported_route
    healthy = [r for r in case.routes if r != failing]
    partner = next(r for r in healthy if r in case._partner_exports)
    owner_only = next(r for r in healthy if r not in case._partner_exports)
    calls = []
    original = grant_repo._Runtime.call

    def observe(runtime, target, rows, requester, entries):
        calls.append(target)
        return original(runtime, target, rows, requester, entries)

    monkeypatch.setattr(grant_repo._Runtime, "call", observe)
    audit = study.GroupAudit(case.routes, case.audit_exports)
    assert not audit.check([owner_only, partner])
    assert calls == [case._endpoints[owner_only], case._endpoints[partner]]
    calls.clear()
    assert audit.check([failing, owner_only, partner])
    assert calls == [case._endpoints[r] for r in (failing, owner_only, partner)]

    def change_behavior(runtime, target, rows, requester, entries):
        result = original(runtime, target, rows, requester, entries)
        if target == case._endpoints[partner]:
            return [r for r in result if r[1] == requester]
        if target == case._endpoints[failing]:
            return grant_repo._expected(rows, requester, entries, True)
        return result

    monkeypatch.setattr(grant_repo._Runtime, "call", change_behavior)
    assert audit.check([partner, owner_only])
    assert not audit.check([failing, owner_only])


def test_halving_selects_every_position_in_at_most_ten_checks():
    # Enumerate the search tree independently of which endpoint the repository generator chooses.
    routes = tuple(f"export-{i:04d}" for i in range(1000))
    lengths = []
    for suspect in routes:
        audit = study.GroupAudit(routes, lambda group, suspect=suspect: suspect in group)
        study.balanced_halving(audit)
        assert audit.selected == suspect
        assert audit.steps[0]["before"] == 1000 and audit.steps[-1]["after"] == 1
        lengths.append(len(audit.steps))
    assert lengths.count(9) == 24 and lengths.count(10) == 976


def test_invalid_duplicate_or_late_group_cannot_spend_an_extra_check():
    audit = study.GroupAudit(["r1", "r2"], lambda group: False)
    for group in ([], ["r1", "r1"], ["unknown"]):
        with pytest.raises(ValueError):
            audit.check(group)
    assert audit.remaining == 10
    for _ in range(10):
        audit.check(["r1"])
    with pytest.raises(grant_repo.BudgetExhausted):
        audit.check(["r1"])
    assert audit.remaining == 0
    with pytest.raises(ValueError):
        audit.select("unknown")
    audit.select("r2")
    with pytest.raises(RuntimeError):
        audit.select("r1")
    with pytest.raises(RuntimeError):
        audit.check(["r1"])


@pytest.mark.parametrize("member", ["a", "b"])
def test_matched_source_and_grade_equal_original_named_run(model, member):
    seed = 41999
    original = grant_policy.rollout(model, seed, member)
    named = study.rollout(model, seed, member, "named")
    unnamed = study.rollout(model, seed, member, "unnamed")
    assert original["report"] == named["report"] == named["repair_report"]
    assert original["report"] == unnamed["repair_report"]
    assert unnamed["selected_route"] not in unnamed["report"] and "/" not in unnamed["report"]
    assert named["group_checks"] == named["endpoint_executions"] == 0
    assert 0 < unnamed["group_checks"] <= 10
    assert unnamed["group_checks"] == len(unnamed["group_steps"])
    assert unnamed["endpoint_executions"] == sum(s["checked"] for s in unnamed["group_steps"])
    assert unnamed["success"] and unnamed["located"] and unnamed["correct_layer"]
    for field in ("steps", "patch", "path", "grade", "actions", "hint", "strategy"):
        assert named[field] == unnamed[field] == original[field]
    assert 0 < unnamed["actions"] <= 24


def test_unlocated_run_keeps_original_grader_and_source_sees_selected_route(model):
    case = grant_repo.generate(41997, "a")
    healthy_owner = next(r for r in case.routes if r not in case._partner_exports)
    ep = study.rollout(model, case.seed, "a", "unnamed", locator=lambda a: a.select(healthy_owner))
    assert ep["selected_route"] == healthy_owner
    assert healthy_owner in ep["repair_report"] and case.reported_route not in ep["repair_report"]
    reproduction = json.loads(ep["steps"][0]["detail"])
    assert reproduction == {"route": healthy_owner, "expected": ["own"], "actual": ["own"]}
    assert not ep["success"] and not ep["located"] and ep["failure_stage"] == "localization"
    assert not ep["grade"]["target_passed"]
    assert ep["grade"]["checks"]["current_partner"]["passed"] == 0

    def overspend(audit):
        for _ in range(11):
            audit.check(audit.routes[:1])

    exhausted = study.rollout(model, case.seed, "a", "unnamed", locator=overspend)
    assert exhausted["group_checks"] == 10 and exhausted["actions"] == 0
    assert exhausted["selected_route"] is exhausted["repair_report"] is None
    assert not exhausted["success"] and exhausted["failure_stage"] == "localization"
    assert exhausted["grade"]["regressions"] == 0
