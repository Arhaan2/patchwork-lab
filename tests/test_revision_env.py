from copy import deepcopy
from itertools import product

import pytest

from patchwork_lab.corpus import specifications
from patchwork_lab.revision_env import (
    BUDGET,
    LEVELS,
    MEMBERS,
    RevisionEnv,
    compact_case,
    layout_signature,
)
from patchwork_lab.scenarios import _evaluate, _parse


def follow(env, parent, *, match=True):
    link = next(link for link in parent["links"] if (link["key"] == parent["selector"]) == match)
    observation, reward, done, truncated, _ = env.step(
        {"type": "inspect", "component": link["component"]}
    )
    assert observation["event"] == "inspection"
    assert reward == -0.01 and not done and not truncated
    return observation["data"]


def trace(env, seed, member, wrong_at=None, retry=False):
    report = env.reset(seed, member)[0]["data"]
    record = report
    records = []
    for depth in range(len(LEVELS)):
        if retry and wrong_at == depth:
            follow(env, record, match=False)
        record = follow(env, record, match=retry or wrong_at != depth)
        records.append(record)
    assert tuple(r["kind"] for r in records) == LEVELS
    return report, records


def choices(report, records):
    binding, source = records[-2:]
    scope = "shared" if binding["sibling_expected"] == report["expected"] else "local"
    edit = "bound" if source["operation"] == "max" else "threshold"
    return scope, edit


def submit(env, records, scope, edit, evidence=None):
    observation, reward, done, truncated, info = env.step(
        {
            "type": "submit",
            "component": records[-2]["candidates"][scope],
            "edit": edit,
            "evidence": [r["component"] for r in records] if evidence is None else evidence,
        }
    )
    assert observation["event"] == "submission" and done and not truncated
    grade = observation["data"]
    assert info["success"] is grade["passed"] and reward == (1 if info["success"] else -1)
    return grade


def all_records(env, seed, member):
    report = env.reset(seed, member)[0]["data"]
    pending = list(report["links"])
    seen = {}
    while pending:
        link = pending.pop()
        obs, _, _, _, _ = env.step({"type": "inspect", "component": link["component"]})
        record = obs["data"]
        assert record["component"] not in seen
        seen[record["component"]] = record
        if record["kind"] == "source":
            assert record["links"] == [] and record["source"]
        else:
            assert len(record["links"]) in (2, 3)
            assert sum(row["key"] == record["selector"] for row in record["links"]) == 1
        pending.extend(record["links"])
    return report, seen


def test_every_advertised_record_exists_and_only_active_revision_changes_between_members():
    for seed in (0, 35, 108):
        opening, records = all_records(RevisionEnv(budget=500), seed, "a")
        other_opening, other = all_records(RevisionEnv(budget=500), seed, "b")
        assert opening == other_opening and records.keys() == other.keys()
        assert opening["investigation_levels"] == len(LEVELS)
        assert opening["source_snapshots"] == sum(r["kind"] == "source" for r in records.values())
        (changed,) = (key for key in records if records[key] != other[key])
        first = records[changed]
        second = other[changed]
        assert first["kind"] == "manifest" and first["selector_name"] == "active_revision"
        assert {key for key in first if first[key] != second[key]} == {"selector"}
        assert {link["key"] for link in first["links"]} == {first["selector"], second["selector"]}
        export = compact_case(seed)
        assert records == export["records"] and changed == export["manifest"]


def test_correct_path_reveals_opposite_repairs_and_probe_results_for_each_pair():
    combos = set()
    positions = {kind: set() for kind in LEVELS}
    for seed in range(24):
        paired = []
        for member in MEMBERS:
            env = RevisionEnv()
            report, records = trace(env, seed, member)
            scope, edit = choices(report, records)
            grade = submit(env, records, scope, edit)
            assert (
                grade["passed"]
                and grade["level_evidence"] == grade["first_choice_correct"] == [True] * 5
            )
            assert grade["first_choices"] == grade["active_route"]
            assert grade["active_route"] == [r["component"] for r in records]
            assert grade["scope_correct"] and grade["edit_correct"] and grade["failures"] == 0
            assert grade["siblings_passed"] == grade["siblings"] and grade["healthy_siblings"] > 0
            assert grade["sibling_regressions"] == 0 and grade["first_wrong_level"] is None
            assert grade["source_before"] == records[-1]["source"]
            source = _parse("retention", records[-1]["source"])
            assert _evaluate("retention", source, report["fixture"]) == report["actual"]
            assert records[-1]["threshold"] == source.argument
            combos.add((scope, edit))
            paired.append((grade["active_route"], scope, edit))
            for parent, child in zip([report, *records[:-1]], records, strict=True):
                positions[child["kind"]].add(
                    next(
                        i
                        for i, link in enumerate(parent["links"])
                        if link["key"] == parent["selector"]
                    )
                )
        assert paired[0][0][0] == paired[1][0][0]
        assert set(paired[0][0][1:]).isdisjoint(paired[1][0][1:])
        assert all(
            before != after for before, after in zip(paired[0][1:], paired[1][1:], strict=True)
        )
    assert len(combos) == 4 and all({0, 1} <= values for values in positions.values())


@pytest.mark.parametrize("depth", range(5))
def test_each_alternate_route_looks_plausible_and_a_retry_can_recover(depth):
    for member in MEMBERS:
        env = RevisionEnv()
        report, active = trace(env, 2, member)
        required = choices(report, active)
        first = submit(env, active, *required)
        _, alternative = trace(env, 2, member, wrong_at=depth)
        assert choices(report, alternative) != required
        wrong = submit(env, alternative, *choices(report, alternative))
        assert wrong["active_route"] == first["active_route"]
        assert wrong["first_wrong_level"] == LEVELS[depth]
        assert (
            wrong["level_evidence"]
            == wrong["first_choice_correct"]
            == [i < depth for i in range(5)]
        )
        assert wrong["failures"] > 0 and not wrong["passed"]
        _, corrected = trace(env, 2, member, wrong_at=depth, retry=True)
        success = submit(env, corrected, *required)
        assert success["passed"] and success["level_evidence"] == [True] * 5
        assert success["first_choice_correct"] == [i != depth for i in range(5)]


def test_every_repair_intervention_matches_independently_executed_behavior_on_both_routes():
    for seed, member, scope, edit in product(
        (1, 2), MEMBERS, ("shared", "local"), ("threshold", "bound")
    ):
        env = RevisionEnv()
        report, records = trace(env, seed, member)
        expected_scope, expected_edit = choices(report, records)
        grade = submit(env, records, scope, edit)
        table = compact_case(seed)["members"][member]["grade_table"][scope][edit]
        assert all(grade[key] == value for key, value in table.items())
        assert grade["scope_correct"] is (scope == expected_scope)
        assert grade["edit_correct"] is (edit == expected_edit)
        assert grade["passed"] is (grade["failures"] == 0)
        assert grade["passed"] is (scope == expected_scope and edit == expected_edit)
        assert grade["failures"] == sum(r["failures"] for r in grade["outcomes"])
        if scope != expected_scope and edit == expected_edit:
            if expected_scope == "local":
                assert grade["sibling_regressions"] > 0 and not grade["target_passed"]
            else:
                assert grade["target_passed"] and grade["siblings_passed"] < grade["siblings"]


@pytest.mark.parametrize("citation", ("skip", "reverse", "repeat", "inactive"))
def test_behaviorally_correct_submission_still_needs_five_ordered_active_citations(citation):
    env = RevisionEnv()
    report, records = trace(env, 1, "a", wrong_at=1 if citation == "inactive" else None)
    oracle_report, active = trace(RevisionEnv(), 1, "a")
    evidence = [r["component"] for r in records]
    if citation == "skip":
        evidence.pop()
    elif citation == "reverse":
        evidence.reverse()
    elif citation == "repeat":
        evidence.append(evidence[-1])
    assert oracle_report == report
    grade = submit(env, records, *choices(report, active), evidence)
    assert grade["failures"] == 0 and not grade["evidence_complete"] and not grade["passed"]


def test_stale_forged_and_unseen_references_and_mutated_observations_cannot_skip_investigation():
    env = RevisionEnv()
    report, records = trace(env, 0, "a")
    fresh, info = env.reset(0, "b")
    assert info == {"budget": BUDGET, "steps": 0, "success": False}
    source_id = records[-1]["component"]
    fresh["data"]["links"][0]["component"] = source_id
    assert env.step({"type": "inspect", "component": source_id})[0]["event"] == "error"
    assert env.reset(0, "b")[0]["data"] == report
    evidence = [source_id]
    rejected = env.step(
        {"type": "submit", "component": "invented", "edit": "bound", "evidence": evidence}
    )
    assert rejected[0]["event"] == "error" and rejected[2] and not rejected[3]
    with pytest.raises(RuntimeError):
        env.step({})
    env = RevisionEnv(budget=1)
    env.reset(0)
    assert env.step({"type": "inspect", "component": "invented"})[3]
    with pytest.raises(RuntimeError):
        env.step({})
    for seed in (True, 1.0, 2**63, -(2**63) - 1):
        with pytest.raises(ValueError):
            env.reset(seed)
    with pytest.raises(ValueError):
        env.reset(1, "x")
    case = compact_case(0)
    initial = deepcopy(case)
    case["records"].clear()
    assert compact_case(0) == initial


def test_corpus_partitions_hold_out_entire_fanout_shapes():
    by_split = {name: set() for name in ("train", "validation", "test")}
    for spec in specifications(count=512):
        widths = layout_signature(spec["seed"])
        by_split[spec["split"]].add(widths)
        assert widths[1] == 2 and set(widths) <= {2, 3}
    assert {v.count(3) for v in by_split["train"]} == {0, 1}
    assert {v.count(3) for v in by_split["validation"]} == {2}
    assert {v.count(3) for v in by_split["test"]} == {3}
    for left, right in (("train", "validation"), ("train", "test"), ("validation", "test")):
        assert by_split[left].isdisjoint(by_split[right])
