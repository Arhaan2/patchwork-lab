"""The eight active records and consumer behavior together determine a verified repair."""

from itertools import product

import pytest

from patchwork_lab.consumer_env import BUDGET, LEVELS, MEMBERS, ConsumerEnv, compact_case
from patchwork_lab.corpus import specifications


def inspect(env, key):
    observation, reward, done, truncated, _ = env.step({"type": "inspect", "component": key})
    assert observation["event"] == "inspection" and reward == -0.01 and not (done or truncated)
    return observation["data"]


def investigate(env, seed, member, *, read_override=False, recover=False):
    report = record = env.reset(seed, member)[0]["data"]
    rows = []
    for kind in LEVELS:
        links = record["links"]
        if kind == "handler":
            schema = rows[2]["export_schema"]
            key = (
                "preferred"
                if record["preferred_min"] <= schema <= record["preferred_max"]
                else "fallback"
            )
        elif kind == "source":
            profile = rows[0]["export_profile"]
            has_own = {"profile": profile, "field": "retention"} in record["profile_fields"]
            key = profile if has_own else "default"
        elif kind == "consumer":
            inherited = next(
                link for link in links if link["effective_rule"] == record["component"]
            )
            override = next(link for link in links if link["effective_rule"] != record["component"])
            if recover:
                inspect(env, override["component"])
            key = (override if read_override else inherited)["key"]
        else:
            key = record["selector"]
        record = inspect(env, next(link["component"] for link in links if link["key"] == key))
        assert record["kind"] == kind
        rows.append(record)
    return report, rows


def submit(env, rows, scope, edit, citations=None):
    observation, reward, done, truncated, _ = env.step(
        {
            "type": "submit",
            "component": rows[3]["candidates"][scope],
            "edit": edit,
            "evidence": [r["component"] for r in rows] if citations is None else citations,
        }
    )
    assert done and not truncated and observation["event"] == "submission"
    grade = observation["data"]
    assert (reward == 1) == grade["passed"]
    return grade


def discover(seed, member):
    env = ConsumerEnv(budget=20000)
    report = env.reset(seed, member)[0]["data"]
    frontier = list(report["links"])
    records = {}
    while frontier:
        key = frontier.pop()["component"]
        assert key not in records
        record = records[key] = inspect(env, key)
        frontier.extend(record["links"])
    return report, records


def test_only_one_contract_expectation_changes_in_entire_paired_graph():
    seed = 27
    a_report, a = discover(seed, "a")
    b_report, b = discover(seed, "b")
    assert a_report == b_report and set(a) == set(b)
    assert a_report["investigation_levels"] == 8
    assert a_report["source_snapshots"] == sum(r["kind"] == "source" for r in a.values())
    (different,) = [k for k in a if a[k] != b[k]]
    assert a[different]["kind"] == "consumer"
    assert {**a[different], "expected": b[different]["expected"]} == b[different]
    fixture = compact_case(seed)
    assert fixture["consumer_record"] == different and fixture["records"] == a
    assert fixture["members"]["b"]["consumer_expected"] == b[different]["expected"]
    for record in a.values():
        if record["kind"] == "binding":
            assert not any("sibling" in k for k in record)
        if record["kind"] == "source":
            assert len(record["links"]) == 2
            assert (
                sum(link["effective_rule"] == record["component"] for link in record["links"]) == 1
            )
            for link in record["links"]:
                prefix, code = link["effective_rule"].split("-")
                assert prefix == "record" and len(code) == 8 and 2**31 <= int(code, 16) < 2**32
                contract = a[link["component"]]
                assert contract["kind"] == "consumer" and not contract["links"]
                assert (
                    contract["consumer"] == link["key"]
                    and contract["effective_rule"] == link["effective_rule"]
                )
                assert ("override_cap" in contract) == (
                    link["effective_rule"] != record["component"]
                )
    fixture["records"][different]["expected"] = -1
    assert compact_case(seed)["records"][different]["expected"] == a[different]["expected"]


def test_all_held_out_pairs_diverge_only_at_scope_and_grade_every_consumer():
    coverage, side_a, positions = set(), set(), set()
    for spec in specifications(count=1000, split="test"):
        seed = spec["seed"]
        outcomes = []
        for member in MEMBERS:
            env = ConsumerEnv()
            report, rows = investigate(env, seed, member)
            source, consumer = rows[-2:]
            wanted = "shared" if consumer["expected"] == report["expected"] else "local"
            edit = "threshold" if source["operation"] == "min" else "bound"
            old = source["fallback_cap"]
            request = consumer["requested_days"]
            assert request > old > report["expected"]
            bound = min if source["operation"] == "min" else max
            assert (
                min(report["fixture"]["requested_days"], bound(source["threshold"], old))
                == report["actual"]
            )
            assert source["source"] == (
                "def apply_policy(sample):\n"
                f"    cap = {source['operation']}({old}, {source['threshold']})\n"
                '    return min(sample["requested_days"], cap)\n'
            )
            assert source["component"] == consumer["effective_rule"]
            positions.add(
                next(
                    i
                    for i, link in enumerate(source["links"])
                    if link["component"] == consumer["component"]
                )
            )
            grade = submit(env, rows, wanted, edit)
            assert grade["passed"] and grade["siblings"] == grade["siblings_passed"] == 2
            assert grade["first_choice_correct"] == grade["level_evidence"] == [True] * 8
            assert grade["active_consumer"] == consumer["component"]
            assert grade["active_source"] == source["component"]
            assert grade["sibling_regressions"] == 0
            assert {o["component"] for o in grade["outcomes"]} == {
                report["component"],
                *(link["key"] for link in source["links"]),
            }
            for o in grade["outcomes"]:
                assert o["checks"] >= 5 and o["passed"]
                assert o["after"] == o["expected"]
            for scope, change in product(("shared", "local"), ("threshold", "bound")):
                if (scope, change) == (wanted, edit):
                    continue
                investigate(env, seed, member)
                failed = submit(env, rows, scope, change)
                assert not failed["passed"] and failed["failures"] > 0
                assert failed["scope_correct"] == (scope == wanted)
                assert failed["edit_correct"] == (change == edit)
                if change == edit:
                    assert failed["target_passed"] and failed["siblings_passed"] == 1
                    assert failed["sibling_regressions"] == (wanted == "local")
            coverage.add((grade["active_handler"], grade["active_rule"], wanted, edit))
            outcomes.append((report, rows, grade, wanted, edit))
        a, b = outcomes
        assert (a[0], a[1][:-1]) == (b[0], b[1][:-1])
        assert a[2]["first_choices"] == b[2]["first_choices"]
        assert a[2]["source_before"] == b[2]["source_before"]
        assert [o["before"] for o in a[2]["outcomes"]] == [o["before"] for o in b[2]["outcomes"]]
        assert a[3] != b[3] and a[4] == b[4]
        side_a.add(a[3])
    assert side_a == {"shared", "local"} and positions == {0, 1}
    assert coverage == set(
        product(
            ("preferred", "fallback"),
            ("profile", "default"),
            ("shared", "local"),
            ("threshold", "bound"),
        )
    )


def test_wrong_consumer_requires_recovery_and_eight_ordered_citations():
    env = ConsumerEnv()
    report, correct = investigate(env, 27, "a")
    scope = "shared" if correct[7]["expected"] == report["expected"] else "local"
    edit = "threshold" if correct[6]["operation"] == "min" else "bound"
    _, wrong = investigate(env, 27, "a", read_override=True)
    assert wrong[7]["effective_rule"] != wrong[6]["component"]
    grade = submit(env, wrong, scope, edit)
    assert not grade["passed"] and grade["failures"] == 0
    assert grade["rule_first_correct"] and not grade["consumer_first_correct"]
    assert grade["first_wrong_level"] == "consumer" and not grade["consumer_cited"]
    investigate(env, 27, "a", recover=True)
    recovered = submit(env, correct, scope, edit)
    assert (
        recovered["passed"]
        and recovered["consumer_cited"]
        and not recovered["consumer_first_correct"]
    )
    ids = [r["component"] for r in correct]
    for citations in (ids[::-1], ids[:-1], ids[1:], [*ids, ids[-1]]):
        investigate(env, 27, "a")
        rejected = submit(env, correct, scope, edit, citations)
        assert not rejected["evidence_complete"] and not rejected["passed"]
    assert env.reset(27, "b")[0]["remaining"] == BUDGET == 10
    for i in range(BUDGET):
        obs, _, terminated, truncated, _ = env.step({"type": "inspect", "component": ids[-1]})
        assert obs["event"] == "error" and not terminated and truncated == (i == BUDGET - 1)
    with pytest.raises(RuntimeError):
        env.step({})
