"""Counterfactuals, citation enforcement and native behavioral checks for schema binding."""

from collections import Counter

import pytest

from patchwork_lab.governing_env import GoverningEnv, _resolved_batch, reference_repair


def open_case(seed, member):
    env = GoverningEnv()
    batch, _ = env.reset(seed, member)
    observation = batch
    while len(observation["data"]["candidates"]) > 1:
        observation = env.step(dict(type="check_group", group="half"))[0]
    (target,) = observation["data"]["candidates"]
    report, _, _, _, info = env.step(dict(type="select_export", component=target))
    assert info["group_checks"] <= 10
    return env, batch, report


def test_contract_intervention_is_solvable_and_changes_only_active_schema():
    scopes = Counter()
    choices = set()
    a_factors = set()
    for seed in range(31000, 31008):
        env_a, batch_a, report_a = open_case(seed, "a")
        env_b, batch_b, report_b = open_case(seed, "b")
        assert batch_a == batch_b and len(set(batch_a["data"]["exports"])) == 1000
        assert report_a == report_b and report_a["data"]["expected"] == 2
        a, b = reference_repair(env_a, report_a), reference_repair(env_b, report_b)
        assert a["scope"] == b["scope"]
        scopes[a["scope"]] += 1
        assert {a["factor"], b["factor"]} == {1000, 1024}
        for member, run in (("a", a), ("b", b)):
            batch = _resolved_batch(seed, member)
            assert batch.target.contract.factor == run["factor"]
            assert [e for e in batch.exports if e.fails(batch.request)] == [batch.target]
        a_factors.add(a["factor"])
        assert a["route"][:-1] == b["route"][:-1] and a["route"][-1] != b["route"][-1]
        assert a["trace"][:7] == b["trace"][:7]
        a_record, b_record = [r["trace"][7]["observation"]["data"] for r in (a, b)]
        assert (
            a_record["kind"] == "consumer"
            and a_record["active_schema"] != b_record["active_schema"]
        )
        assert {key for key in a_record if a_record[key] != b_record[key]} == {"active_schema"}
        choices.add(a_record["contract_options"][0]["schema"] == a_record["active_schema"])
        for run in (a, b):
            grade = run["grade"]
            assert run["success"] and grade["behavioral_passed"] and grade["citation_correct"]
            assert grade["scope_correct"] and grade["edit_correct"] and grade["evidence_complete"]
            assert grade["checks"] == 3 * len(grade["checked_inputs"])
            assert grade["siblings_passed"] == grade["siblings"] == 2
            assert grade["sibling_regressions"] == 0
            assert grade["witness_factors"] == [1000, 1024]
            boundary = 1023 // run["factor"]
            assert grade["boundary"] == dict(reading=1023, expected=boundary, actual=boundary)
            assert len(run["trace"]) == 10 and run["trace"][-1]["observation"]["remaining"] == 0
    assert scopes == {"shared": 4, "local": 4}
    assert choices == {True, False} and a_factors == {1000, 1024}


def test_contract_visibility_is_per_episode_and_inactive_record_is_plausible():
    env, _, report = open_case(31001, "a")
    run = reference_repair(env, report)
    env, _, _ = open_case(31001, "a")
    assert env.step(dict(type="inspect", component=run["citation"]))[0]["event"] == "error"

    env, _, _ = open_case(31001, "a")
    for step in run["trace"][:8]:
        obs = env.step(step["action"])[0]
    inactive = next(x for x in obs["data"]["contract_options"] if x["component"] != run["citation"])
    record = env.step(dict(type="inspect", component=inactive["component"]))[0]["data"]
    assert record["schema"] == inactive["schema"] and record["kind"] == "unit_contract"
    alternate = record["contract"]["fine_per_coarse"]
    assert {alternate, run["factor"]} == {1000, 1024}
    action = run["trace"][-1]["action"]
    obs, reward, done, truncated, _ = env.step(
        {
            **action,
            "citation": inactive["component"],
            "evidence": [*run["route"][:-1], inactive["component"]],
        }
    )
    grade = obs["data"]
    assert done and not truncated and reward == -1
    assert grade["behavioral_passed"] and not grade["citation_correct"] and not grade["passed"]


@pytest.mark.parametrize("problem", ["legacy", "uninspected", "order", "alternate", "wrong_scope"])
def test_native_submission_distinguishes_evidence_from_behavior_and_consumer_regressions(problem):
    for seed in (31000, 31001):
        env, _, report = open_case(seed, "a")
        run = reference_repair(env, report)
        env, _, _ = open_case(seed, "a")
        limit = 8 if problem in ("legacy", "uninspected") else 9
        for step in run["trace"][:limit]:
            env.step(step["action"])
        action = dict(run["trace"][-1]["action"])
        if problem in ("legacy", "uninspected"):
            action["evidence"] = run["route"][:-1]
            if problem == "legacy":
                del action["citation"]
        if problem == "order":
            action["evidence"] = run["route"][:-2] + run["route"][-2:][::-1]
        if problem == "alternate":
            action["factor"] = 1024 if run["factor"] == 1000 else 1000
        if problem == "wrong_scope":
            candidates = run["trace"][5]["observation"]["data"]["candidates"]
            action["component"] = candidates["local" if run["scope"] == "shared" else "shared"]
        obs, reward, done, truncated, _ = env.step(action)
        assert done and not truncated and reward == -1
        grade = obs["data"]
        if problem == "uninspected":
            assert obs["event"] == "error" and "inspected" in grade["message"]
            continue
        assert obs["event"] == "submission" and not grade["passed"]
        assert grade["behavioral_passed"] == (problem in ("legacy", "order"))
        assert grade["citation_correct"] == (problem != "legacy")
        if problem == "alternate":
            assert grade["boundary"]["expected"] != grade["boundary"]["actual"]
            assert (
                report["data"]["fixture"]["reading"] // action["factor"]
                == report["data"]["expected"]
            )
        if problem == "wrong_scope":
            assert grade["siblings_passed"] < 2 and not grade["scope_correct"]
            assert grade["sibling_regressions"] == (run["scope"] == "local")
