from itertools import product

import pytest

from patchwork_lab.scenarios import _evaluate, _parse
from patchwork_lab.trace_env import BUDGET, MEMBERS, TraceEnv


def open_record(env, parent, role):
    link = next(link for link in parent["links"] if link["role"] == role)
    observed, reward, done, truncated, _ = env.step(
        {"type": "inspect", "component": link["component"]}
    )
    assert observed["event"] == "inspection" and reward < 0 and not (done or truncated)
    return observed["data"]


def trace(env, seed, member, final=("sibling", "source")):
    report = env.reset(seed, member)[0]["data"]
    config = open_record(env, report, "configuration")
    binding = open_record(env, config, "binding")
    records = [open_record(env, binding, role) for role in final]
    evidence = [record["component"] for record in (config, binding, *records)]
    return report, config, binding, *records, evidence


def submit(env, binding, scope, edit, evidence):
    observed, reward, done, truncated, info = env.step(
        {
            "type": "submit",
            "component": binding["candidates"][scope],
            "edit": edit,
            "evidence": evidence,
        }
    )
    assert observed["event"] == "submission" and done and not truncated
    grade = observed["data"]
    assert grade["passed"] is info["success"] and reward == (1.0 if grade["passed"] else -1.0)
    return grade


def test_quartet_observations_expose_each_decision_only_on_its_own_branch():
    orders, depths, leaves = set(), set(), set()
    for seed in range(32):
        observations = [trace(TraceEnv(), seed, member) for member in MEMBERS]
        opening, config, binding, sibling, source, evidence = observations[0]
        assert all(row[:3] == (opening, config, binding) for row in observations)
        assert all(row[-1] == evidence for row in observations)
        orders.add(tuple(link["role"] for link in binding["links"]))
        depths.add(opening["depth"])
        leaves.add(opening["component"])
        assert opening["leaves"] == 1000
        for role in ("candidates", "scope", "edit", "member", "source"):
            assert role not in opening
        assert observations[1][3] == sibling
        assert observations[2][3] == observations[3][3] != sibling
        assert sibling["expected"] == opening["expected"]
        assert observations[2][3]["expected"] == opening["actual"]
        assert observations[2][4] == source
        assert observations[1][4] == observations[3][4] != source
        for observation in observations:
            parsed = _parse("retention", observation[4]["source"])
            assert _evaluate("retention", parsed, opening["fixture"]) == opening["actual"]
    assert depths == {7, 8} and len(orders) >= 4 and len(leaves) >= 30


@pytest.mark.parametrize("member", MEMBERS)
@pytest.mark.parametrize(
    ("scope", "edit"), list(product(("shared", "local"), ("threshold", "bound")))
)
def test_four_actions_are_graded_from_real_before_after_behavior(member, scope, edit):
    for seed in (0, 27, 219):
        env = TraceEnv()
        report, _, binding, _, source, evidence = trace(env, seed, member)
        grade = submit(env, binding, scope, edit, evidence)
        correct_scope, correct_edit = member.split("-")
        assert grade["scope_correct"] is (scope == correct_scope)
        assert grade["edit_correct"] is (edit == correct_edit)
        assert grade["passed"] is (member == f"{scope}-{edit}")
        assert grade["passed"] is (grade["failures"] == 0)
        assert grade["scope"] == scope and grade["edit"] == edit and grade["evidence_complete"]
        assert grade["source_before"] == source["source"]
        before, after = (
            _parse("retention", grade[key]) for key in ("source_before", "source_after")
        )
        if edit == "threshold":
            assert after.operation == before.operation and after.argument == report["expected"]
        else:
            assert after.operation == "min" and after.argument == before.argument
        assert grade["healthy_siblings"] >= 1
        assert grade["siblings_passed"] == sum(row["passed"] for row in grade["outcomes"][1:])
        assert grade["failures"] == sum(row["failures"] for row in grade["outcomes"])
        if correct_scope == "local":
            assert grade["healthy_siblings"] == grade["siblings"]
        if grade["passed"]:
            assert (
                grade["sibling_regressions"] == 0 and grade["siblings_passed"] == grade["siblings"]
            )
        elif correct_scope == "local" and scope == "shared" and correct_edit == edit:
            assert grade["sibling_regressions"] > 0 and not grade["target_passed"]
        elif correct_scope == "shared" and scope == "local" and correct_edit == edit:
            assert grade["target_passed"] and grade["siblings_passed"] < grade["siblings"]


def test_only_observed_references_unlock_records_and_only_current_evidence_counts():
    seed = 99
    records = trace(TraceEnv(), seed, MEMBERS[0])
    source_id = records[4]["component"]
    env = TraceEnv()
    opened, info = env.reset(seed, MEMBERS[0])
    assert opened["remaining"] == info["budget"] == BUDGET
    blocked = env.step({"type": "inspect", "component": source_id})
    assert blocked[0]["event"] == "error" and blocked[0]["remaining"] == BUDGET - 1
    opened["data"]["links"][0]["component"] = source_id
    assert env.step({"type": "inspect", "component": source_id})[0]["event"] == "error"
    missing = env.step(
        {
            "type": "submit",
            "component": records[2]["candidates"]["shared"],
            "edit": "threshold",
            "evidence": records[-1],
        }
    )
    assert missing[0]["event"] == "error" and missing[2] and missing[1] == -1
    with pytest.raises(RuntimeError):
        env.step({})


@pytest.mark.parametrize("citation", ("missing", "inverted", "both"))
def test_behavioral_repair_needs_a_cited_path_and_allows_either_final_read_order(citation):
    env = TraceEnv(budget=5)
    _, _, binding, *_, evidence = trace(env, 12, "local-bound", ("source", "sibling"))
    if citation == "missing":
        evidence.pop()
    elif citation == "inverted":
        evidence.reverse()
    grade = submit(env, binding, "local", "bound", evidence)
    assert grade["failures"] == 0
    assert grade["passed"] is grade["evidence_complete"] is (citation == "both")


def test_invalid_action_costs_budget_but_cannot_mutate_episode():
    env = TraceEnv(budget=1)
    env.reset(2, MEMBERS[-1])
    obs, reward, done, truncated, info = env.step(None)
    assert obs["event"] == "error" and reward < 0 and not done and truncated
    assert info["steps"] == 1
    with pytest.raises(RuntimeError):
        env.step({})
    with pytest.raises(ValueError):
        env.reset(True)
    with pytest.raises(ValueError):
        env.reset(1, "unexpected")
