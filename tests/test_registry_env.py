"""Verify eligibility from public records, ordered citations and the actual repaired behavior."""

from collections import defaultdict
from itertools import product

import pytest

from patchwork_lab.corpus import specifications
from patchwork_lab.registry_env import (
    BUDGET,
    HANDLERS,
    LEVELS,
    MEMBERS,
    RegistryEnv,
    compact_case,
    layout_signature,
)
from patchwork_lab.scenarios import _evaluate, _parse


def read(env, link):
    obs, reward, done, truncated, _ = env.step({"type": "inspect", "component": link["component"]})
    assert obs["event"] == "inspection" and reward == -0.01 and not (done or truncated)
    return obs["data"]


def graph(seed, member):
    env = RegistryEnv(budget=1000)
    report = env.reset(seed, member)[0]["data"]
    unseen = list(report["links"])
    records = {}
    while unseen:
        record = read(env, unseen.pop())
        assert record["component"] not in records
        records[record["component"]] = record
        unseen.extend(record["links"])
    return report, records


def trace(env, seed, member, *, wrong_at=None, recover=False):
    report = env.reset(seed, member)[0]["data"]
    record = report
    rows = []
    for index in range(len(LEVELS)):
        if index == 5:
            schema = rows[2]["export_schema"]
            lower, upper = record["preferred_min"], record["preferred_max"]
            selected = "preferred" if lower <= schema <= upper else "fallback"
        else:
            selected = record["selector"]
        match = next(link for link in record["links"] if link["key"] == selected)
        alternate = next(link for link in record["links"] if link["key"] != selected)
        if index == wrong_at and recover:
            read(env, alternate)
        record = read(env, alternate if index == wrong_at and not recover else match)
        rows.append(record)
    assert tuple(r["kind"] for r in rows) == LEVELS
    return report, rows


def repair(report, rows):
    scope = "shared" if rows[3]["sibling_expected"] == report["expected"] else "local"
    edit = "threshold" if rows[5]["operation"] == "min" else "bound"
    return scope, edit


def submit(env, rows, scope, edit, evidence=None):
    obs, reward, done, truncated, info = env.step(
        {
            "type": "submit",
            "component": rows[3]["candidates"][scope],
            "edit": edit,
            "evidence": [r["component"] for r in rows] if evidence is None else evidence,
        }
    )
    assert obs["event"] == "submission" and done and not truncated
    assert obs["data"]["passed"] is info["success"] is (reward == 1)
    return obs["data"]


@pytest.mark.parametrize("seed", [0, 20, 27])
def test_all_reachable_records_change_in_one_numeric_endpoint_only(seed):
    report, a = graph(seed, "a")
    opening, b = graph(seed, "b")
    assert opening == report and a.keys() == b.keys()
    assert report["investigation_levels"] == 6
    assert report["source_snapshots"] == sum(rec["kind"] == "source" for rec in a.values())
    (different,) = (key for key in a if a[key] != b[key])
    (field,) = (key for key in a[different] if a[different][key] != b[different][key])
    assert field in ("preferred_min", "preferred_max")
    assert a[different]["kind"] == "registry" and type(a[different][field]) is int
    fixture = compact_case(seed)
    assert fixture["registry"] == different and fixture["records"] == a
    for records in (a, b):
        for record in records.values():
            assert ("export_schema" in record) == (record["kind"] == "configuration")
            if record["kind"] == "registry":
                assert record["selector"] is record["selector_name"] is None
                assert {link["key"] for link in record["links"]} == set(HANDLERS)
            elif record["kind"] != "source":
                assert sum(link["key"] == record["selector"] for link in record["links"]) == 1


def test_held_out_cases_require_schema_and_range_and_cover_scope_and_edit_independently():
    range_to_schema_roles = defaultdict(set)
    range_positions = set()
    repair_cases = set()
    role_positions = set()
    first_members = set()
    for spec in specifications(count=1000, split="test"):
        seed = spec["seed"]
        assert layout_signature(seed).count(3) == 3
        pair = []
        for member in MEMBERS:
            env = RegistryEnv()
            report, rows = trace(env, seed, member)
            chosen = repair(report, rows)
            grade = submit(env, rows, *chosen)
            assert grade["passed"] and grade["handler_first_correct"] and grade["handler_cited"]
            assert grade["active_route"] == grade["first_choices"] == grade["evidence"]
            assert grade["failures"] == grade["sibling_regressions"] == 0
            assert (
                grade["scope_correct"]
                and grade["edit_correct"]
                and grade["source_before"] == rows[-1]["source"]
            )
            assert (
                _evaluate("retention", _parse("retention", rows[-1]["source"]), report["fixture"])
                == report["actual"]
            )
            role = grade["active_handler"]
            schema = rows[2]["export_schema"]
            low, high = rows[4]["preferred_min"], rows[4]["preferred_max"]
            assert low <= high and (role == "preferred") == (low <= schema <= high)
            assert (
                grade["active_source"] == rows[5]["component"]
                and grade["active_registry"] == rows[4]["component"]
            )
            position = (
                "below"
                if schema < low
                else "above"
                if schema > high
                else "lower"
                if schema == low
                else "upper"
                if schema == high
                else "inside"
            )
            range_positions.add(position)
            range_to_schema_roles[low, high].add((schema, role))
            role_positions.add(
                (role, next(i for i, link in enumerate(rows[4]["links"]) if link["key"] == role))
            )
            repair_cases.add((role, *chosen))
            pair.append((grade["active_route"], schema, role))
        first_members.add(pair[0][2])
        assert pair[0][0][:-1] == pair[1][0][:-1] and pair[0][0][-1] != pair[1][0][-1]
        assert pair[0][1] == pair[1][1] and pair[0][2] != pair[1][2]
    assert range_positions == {"below", "above", "inside", "lower", "upper"}
    assert any(
        {role for _, role in items} == set(HANDLERS) for items in range_to_schema_roles.values()
    )
    assert role_positions == set(product(HANDLERS, range(2))) and first_members == set(HANDLERS)
    assert repair_cases == set(product(HANDLERS, ("shared", "local"), ("bound", "threshold")))


@pytest.mark.parametrize("wrong_at", range(6))
def test_alternative_records_remain_inspectable_and_one_spare_read_can_recover(wrong_at):
    for member in MEMBERS:
        env = RegistryEnv()
        report, bad = trace(env, 27, member, wrong_at=wrong_at)
        failure = submit(env, bad, *repair(report, bad))
        assert failure["first_wrong_level"] == LEVELS[wrong_at]
        assert not failure["evidence_complete"] and not failure["passed"]
        report, fixed = trace(env, 27, member, wrong_at=wrong_at, recover=True)
        grade = submit(env, fixed, *repair(report, fixed))
        assert grade["passed"] and grade["handler_cited"]
        assert grade["handler_first_correct"] == (wrong_at != 5)
        assert grade["first_choice_correct"] == [i != wrong_at for i in range(6)]


def test_inactive_source_cannot_verify_even_when_the_active_patch_was_guessed():
    for member in MEMBERS:
        env = RegistryEnv()
        report, good = trace(env, 27, member)
        owner, edit = repair(report, good)
        _, wrong = trace(env, 27, member, wrong_at=5)
        assert good[-1]["component"] != wrong[-1]["component"]
        grade = submit(env, wrong, owner, edit)
        assert grade["failures"] == 0 and not grade["passed"]
        assert not grade["handler_first_correct"] and not grade["handler_cited"]
        for evidence in ([r["component"] for r in good][::-1], [r["component"] for r in good[1:]]):
            trace(env, 27, member)
            grade = submit(env, good, owner, edit, evidence)
            assert grade["failures"] == 0 and not grade["passed"]


def test_unknown_stale_or_forged_evidence_rejected_and_unseen_records_stay_hidden():
    env = RegistryEnv()
    _, rows = trace(env, 27, "a")
    hidden = rows[-1]["component"]
    report, info = env.reset(27, "b")
    assert info["budget"] == BUDGET and info["steps"] == 0
    report["data"]["links"].append({"key": "fake", "component": hidden})
    assert env.step({"type": "inspect", "component": hidden})[0]["event"] == "error"
    bad, reward, done, _, _ = env.step(
        {"type": "submit", "component": "fake", "edit": "bound", "evidence": [hidden]}
    )
    assert bad["event"] == "error" and done and reward == -1
    with pytest.raises(RuntimeError):
        env.step({})
    for invalid in (2**63, True, None):
        with pytest.raises(ValueError):
            env.reset(invalid, "a")
    with pytest.raises(ValueError):
        env.reset(1, "wrong")
    short = RegistryEnv(budget=1)
    short.reset(27, "b")
    assert short.step({"type": "inspect", "component": hidden})[3]


@pytest.mark.parametrize("seed", [0, 27])
def test_every_intervention_tests_both_source_semantics_and_sibling_ownership(seed):
    for scope, edit, member in product(("shared", "local"), ("bound", "threshold"), MEMBERS):
        env = RegistryEnv()
        report, rows = trace(env, seed, member)
        grade = submit(env, rows, scope, edit)
        expected_scope, expected_edit = repair(report, rows)
        assert grade["scope_correct"] == (scope == expected_scope)
        assert grade["edit_correct"] == (edit == expected_edit)
        assert (
            grade["passed"]
            == (grade["failures"] == 0)
            == ((scope, edit) == (expected_scope, expected_edit))
        )
        assert grade["failures"] == sum(outcome["failures"] for outcome in grade["outcomes"])
        if expected_scope == "local" and scope == "shared" and edit == expected_edit:
            assert grade["sibling_regressions"] > 0
