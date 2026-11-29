"""Resolve both sides of the profile pair using only public observations."""

from collections import defaultdict
from itertools import product

import pytest

from patchwork_lab.corpus import specifications
from patchwork_lab.profile_env import (
    BUDGET,
    HANDLERS,
    LEVELS,
    MEMBERS,
    PROFILES,
    RULES,
    ProfileEnv,
    compact_case,
    layout_signature,
)
from patchwork_lab.scenarios import _evaluate, _parse


def inspect(env, component):
    observation, reward, done, truncated, _ = env.step({"type": "inspect", "component": component})
    assert observation["event"] == "inspection" and reward == -0.01 and not (done or truncated)
    return observation["data"]


def trace(env, seed, member, *, use_other_profile=False, recover=False):
    opening, info = env.reset(seed, member)
    assert info["budget"] == BUDGET
    report = record = opening["data"]
    rows = []
    for kind in LEVELS:
        key = record["selector"]
        if kind == "handler":
            schema = rows[2]["export_schema"]
            key = (
                "preferred"
                if record["preferred_min"] <= schema <= record["preferred_max"]
                else "fallback"
            )
        if kind == "source":
            profile = rows[0]["export_profile"]
            fields = {entry["profile"]: entry["field"] for entry in record["profile_fields"]}
            key = profile if fields[profile] == "retention" else "default"
            other = next(p for p, field in fields.items() if p != profile and field == "retention")
            if use_other_profile:
                key = other
            if recover:
                inspect(
                    env, next(link["component"] for link in record["links"] if link["key"] == other)
                )
        component = next(link["component"] for link in record["links"] if link["key"] == key)
        record = inspect(env, component)
        assert record["kind"] == kind
        rows.append(record)
    return report, rows


def patch(report, rows):
    scope = "shared" if rows[3]["sibling_expected"] == report["expected"] else "local"
    edit = "threshold" if rows[-1]["operation"] == "min" else "bound"
    return scope, edit


def submit(env, rows, choice, evidence=None):
    scope, edit = choice
    ids = [row["component"] for row in rows]
    observation, reward, terminated, truncated, info = env.step(
        {
            "type": "submit",
            "component": rows[3]["candidates"][scope],
            "edit": edit,
            "evidence": ids if evidence is None else evidence,
        }
    )
    assert observation["event"] == "submission" and terminated and not truncated
    assert info["success"] == observation["data"]["passed"] == (reward == 1)
    return observation["data"]


def discover(seed, member):
    env = ProfileEnv(budget=4096)
    report = env.reset(seed, member)[0]["data"]
    pending = list(report["links"])
    records = {}
    while pending:
        component = pending.pop()["component"]
        assert component not in records
        record = records[component] = inspect(env, component)
        pending.extend(record["links"])
    return report, records


@pytest.mark.parametrize("seed", [17, 27])
def test_only_one_leaf_field_differs_across_the_entire_public_graph(seed):
    report, a = discover(seed, "a")
    opening, b = discover(seed, "b")
    assert report == opening and report["investigation_levels"] == 7 and a.keys() == b.keys()
    assert report["source_snapshots"] == sum(row["kind"] == "source" for row in a.values())
    (handler,) = (key for key in a if a[key] != b[key])
    assert a[handler]["kind"] == "handler" and a[handler]["links"] == b[handler]["links"]
    fixture = compact_case(seed)
    assert fixture["handler_record"] == handler and fixture["records"] == a
    fields_a, fields_b = a[handler]["profile_fields"], b[handler]["profile_fields"]
    assert {**a[handler], "profile_fields": fields_b} == b[handler]
    assert fields_a == fixture["members"]["a"]["profile_fields"]
    assert fields_b == fixture["members"]["b"]["profile_fields"]
    (different,) = ((x, y) for x, y in zip(fields_a, fields_b, strict=True) if x != y)
    profile = a[fixture["members"]["a"]["route"][0]]["export_profile"]
    assert different[0]["profile"] == different[1]["profile"] == profile
    assert {x["field"] for x in different} == {"compression", "retention"}
    for row in a.values():
        assert ("export_profile" in row) == (row["kind"] == "manifest")
        assert ("profile_fields" in row) == (row["kind"] == "handler")
    # Tampering with an exported fixture cannot alter a future episode.
    fixture["records"][handler]["links"].clear()
    assert compact_case(seed)["records"][handler]["links"] == a[handler]["links"]


def test_every_held_out_pair_uses_a_shared_handler_and_opposite_effective_rules():
    coverage = set()
    positions = set()
    active_profiles = set()
    observed_tables = defaultdict(set)
    role_for_a = set()
    for spec in specifications(count=1000, split="test"):
        seed = spec["seed"]
        assert layout_signature(seed).count(3) == 3
        results = []
        for member in MEMBERS:
            env = ProfileEnv()
            report, rows = trace(env, seed, member)
            scope, edit = patch(report, rows)
            grade = submit(env, rows, (scope, edit))
            assert grade["passed"] and grade["failures"] == grade["sibling_regressions"] == 0
            assert grade["first_choices"] == grade["active_route"] == grade["evidence"]
            assert all(grade["first_choice_correct"]) and all(grade["level_evidence"])
            assert grade["active_registry"] == rows[4]["component"]
            assert grade["active_handler_record"] == rows[5]["component"]
            assert grade["active_source"] == rows[-1]["component"]
            schema = rows[2]["export_schema"]
            assert (grade["active_handler"] == "preferred") == (
                rows[4]["preferred_min"] <= schema <= rows[4]["preferred_max"]
            )
            assert grade["source_before"] == rows[-1]["source"]
            assert (
                _evaluate("retention", _parse("retention", rows[-1]["source"]), report["fixture"])
                == report["actual"]
            )
            profile = rows[0]["export_profile"]
            table = {entry["profile"]: entry["field"] for entry in rows[5]["profile_fields"]}
            assert set(table) == set(PROFILES) and any(
                name != profile and field == "retention" for name, field in table.items()
            )
            role = grade["active_rule"]
            assert (role == "profile") == (table[profile] == "retention")
            links = rows[5]["links"]
            index = next(
                i for i, link in enumerate(links) if link["component"] == rows[-1]["component"]
            )
            assert links[index]["key"] == (profile if role == "profile" else "default")
            positions.add((role, index))
            active_profiles.add(profile)
            coverage.add((grade["active_handler"], role, scope, edit))
            observed_tables[tuple(sorted(table.items()))].add((profile, role))
            results.append((profile, grade))
        (profile_a, a), (profile_b, b) = results
        role_for_a.add(a["active_rule"])
        assert profile_a == profile_b and a["active_handler"] == b["active_handler"]
        assert set((a["active_rule"], b["active_rule"])) == set(RULES)
        assert a["active_route"][:-1] == b["active_route"][:-1]
        assert a["active_route"][-1] != b["active_route"][-1]
    assert any(
        {role for _, role in variants} == set(RULES) for variants in observed_tables.values()
    )
    assert positions == set(product(RULES, range(4)))
    assert active_profiles == set(PROFILES) and role_for_a == set(RULES)
    assert coverage == set(product(HANDLERS, RULES, ("shared", "local"), ("bound", "threshold")))


@pytest.mark.parametrize("member", MEMBERS)
def test_unrelated_retention_and_incomplete_citations_cannot_earn_a_verified_repair(member):
    env = ProfileEnv()
    report, rows = trace(env, 27, member)
    choice = patch(report, rows)
    evidence = [r["component"] for r in rows]
    _, wrong = trace(env, 27, member, use_other_profile=True)
    grade = submit(env, wrong, choice)
    assert grade["failures"] == 0 and not grade["passed"]
    assert grade["handler_first_correct"] and not grade["rule_first_correct"]
    assert not grade["rule_cited"] and grade["first_wrong_level"] == "source"
    for incomplete in (evidence[::-1], evidence[:-1], evidence[1:]):
        trace(env, 27, member)
        grade = submit(env, rows, choice, evidence=incomplete)
        assert grade["failures"] == 0 and not grade["passed"]
    trace(env, 27, member, recover=True)
    recovered = submit(env, rows, choice)
    assert recovered["passed"] and recovered["rule_cited"] and not recovered["rule_first_correct"]


def test_new_episode_hides_previously_seen_sources_and_uses_a_nine_action_budget():
    env = ProfileEnv()
    _, prior = trace(env, 27, "a")
    opening, _ = env.reset(27, "b")
    assert opening["remaining"] == BUDGET == 9
    for step in range(1, BUDGET + 1):
        obs, _, terminated, truncated, _ = env.step(
            {"type": "inspect", "component": prior[-1]["component"]}
        )
        assert obs["event"] == "error" and not terminated and truncated == (step == BUDGET)
    with pytest.raises(RuntimeError):
        env.step({})
