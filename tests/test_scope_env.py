import pytest

from patchwork_lab.scenarios import reference_source
from patchwork_lab.scope_env import SCOPE_VERSION, ScopeEnv


def submission(report, scope, evidence=(), source=None):
    return {
        "type": "submit",
        "component": report["candidates"][scope],
        "source": source
        if source is not None
        else reference_source("retention", report["expected"]),
        "evidence": list(evidence),
    }


def test_members_are_indistinguishable_until_the_inheriting_sibling_is_opened():
    layouts, orders, depths = set(), set(), set()
    for seed in range(48):
        left, right = ScopeEnv(), ScopeEnv()
        opened, info = left.reset(seed, "shared")
        assert (opened, info) == right.reset(seed, "local")
        report = opened["data"]
        assert report["version"] == SCOPE_VERSION and report["leaves"] == 1000
        layouts.add((report["component"], report["candidates"]["shared"]))
        orders.add(tuple(record["kind"] for record in report["records"]))
        depths.add(report["depth"])
        for record in report["records"]:
            action = {"type": "inspect", "component": record["component"]}
            first = left.step(action)
            second = right.step(action)
            assert first[1:] == second[1:]
            one, two = first[0]["data"], second[0]["data"]
            if record["kind"] == "inherited":
                assert one["expected"] == report["expected"] and two["expected"] == report["actual"]
                assert one["actual"] == two["actual"] == report["actual"]
            else:
                assert one == two
    assert len(layouts) == 48 and len(orders) == 6 and depths == {7, 8}


@pytest.mark.parametrize("seed", [0, 3, 17, 72, 276])
@pytest.mark.parametrize("member", ["local", "shared"])
@pytest.mark.parametrize("scope", ["local", "shared"])
def test_same_source_graded_against_all_sibling_contracts(seed, member, scope):
    env = ScopeEnv(budget=1)
    report = env.reset(seed, member)[0]["data"]
    observed, reward, done, truncated, info = env.step(submission(report, scope))
    grade = observed["data"]
    assert done and not truncated and info["steps"] == 1
    assert grade["passed"] == info["success"] == (member == scope)
    assert grade["target_passed"] and grade["scope"] == scope
    assert reward == (1.0 if member == scope else -1.0)
    outcomes = grade["outcomes"]
    assert len(outcomes) == 1 + grade["siblings"] and grade["siblings"] >= 2
    assert sum(row["checks"] for row in outcomes) == grade["checks"]
    assert sum(row["failures"] for row in outcomes) == grade["failures"]
    assert grade["healthy_siblings"] >= 1
    if scope == member:
        assert grade["siblings_passed"] == grade["siblings"]
        assert grade["sibling_regressions"] == 0
    elif scope == "shared":
        assert grade["sibling_regressions"] == grade["siblings"] - grade["siblings_passed"] > 0
        assert grade["healthy_siblings"] == grade["siblings"]
    else:
        assert grade["siblings_passed"] < grade["siblings"]
        assert grade["sibling_regressions"] == 0
    with pytest.raises(RuntimeError):
        env.step(submission(report, member))


@pytest.mark.parametrize("member", ["shared", "local"])
def test_right_scope_with_fixture_only_source_still_fails(member):
    env = ScopeEnv()
    report = env.reset(9, member)[0]["data"]
    source = f"def apply_policy(sample):\n    return {report['expected']}\n"
    grade = env.step(submission(report, member, source=source))[0]["data"]
    target = grade["outcomes"][0]
    assert target["after"] == target["expected"]
    assert not grade["passed"] and not target["passed"] and target["failures"] > 0


def test_citations_are_episode_local_and_a_submission_is_final():
    env = ScopeEnv(budget=2)
    report = env.reset(12, "local")[0]["data"]
    record = report["records"][0]["component"]
    env.step({"type": "inspect", "component": record})
    accepted, _, done, _, _ = env.step(submission(report, "local", [record]))
    assert done and accepted["data"]["passed"] and accepted["data"]["evidence"] == [record]
    env.reset(12, "local")
    rejected, reward, done, truncated, info = env.step(submission(report, "local", [record]))
    assert rejected["event"] == "error"
    assert reward < 0 and done and not truncated and not info["success"]
    with pytest.raises(RuntimeError):
        env.step(submission(report, "local"))


def test_output_mutation_invalid_inspections_and_budget():
    env = ScopeEnv(budget=2)
    with pytest.raises(RuntimeError):
        env.step({})
    report = env.reset(-11)[0]["data"]
    record = report["records"][0]
    action = {"type": "inspect", "component": record["component"]}
    record["component"] = "edited-by-client"
    opened = env.step(action)[0]
    assert opened["event"] == "inspection"
    opened["data"]["kind"] = "edited-by-client"
    last, reward, done, truncated, _ = env.step({"type": "inspect", "component": {}})
    assert last["event"] == "error" and reward < 0 and not done and truncated
    with pytest.raises(RuntimeError):
        env.step(action)
    env.reset(-11)
    assert env.step(action)[0]["data"]["kind"] == record["kind"]


@pytest.mark.parametrize("seed,member", [(True, "shared"), (2**63, "shared"), (2, "unexpected")])
def test_reject_invalid_selectors(seed, member):
    with pytest.raises(ValueError):
        ScopeEnv().reset(seed, member)


def test_reject_invalid_budget_and_unsupported_source():
    with pytest.raises(ValueError):
        ScopeEnv(budget=0)
    env = ScopeEnv()
    report = env.reset(2)[0]["data"]
    obs, reward, done, truncated, _ = env.step(submission(report, "shared", source="nonsense"))
    assert obs["event"] == "error" and reward < 0 and done and not truncated
