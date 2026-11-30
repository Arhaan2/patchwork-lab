"""Native mixed telemetry edits, rounded witnesses and the contract intervention."""

from collections import Counter, defaultdict

import pytest

from patchwork_lab.factor_env import SCALES, FactorEnv, _batch, reference_repair
from patchwork_lab.telemetry_stream.converters import converter


def open_case(seed, member, masked=False):
    env = FactorEnv(mask_contract=masked)
    obs = env.reset(seed, member)[0]
    batch = obs
    while len(obs["data"]["candidates"]) > 1:
        obs = env.step({"type": "check_group", "group": "half"})[0]
    (target,) = obs["data"]["candidates"]
    obs = env.step({"type": "select_export", "component": target})[0]
    assert obs["event"] == "report"
    return env, obs, batch


def test_every_stratum_has_real_unique_faults_and_same_source_different_repairs():
    counts = Counter()
    witnesses = defaultdict(set)
    modules = defaultdict(set)
    for seed in range(25000, 25008):
        batch = _batch(seed)
        assert len(set(x.component for x in batch.exports)) == len(batch.exports) == 1000
        assert [s for s in batch.exports if s.fails(batch.request)] == [batch.target]
        members = set()
        for member in ("a", "b"):
            env, initial, _ = open_case(seed, member)
            repair = reference_repair(env, initial)
            grade = repair["grade"]
            assert grade["checks"] == 24 and grade["failures"] == grade["sibling_regressions"] == 0
            assert grade["passed"] and grade["edit_correct"] and grade["scope_correct"]
            assert grade["source_before"] != grade["source_after"]
            members.add(grade["scope"])
            counts[grade["defect"], grade["installed_operation"], grade["scope"]] += 1
            modules[grade["source_before"]].add(grade["defect"])
            if grade["ambiguous_witness"]:
                assert grade["witness_factors"] == [1000, 1024]
                witnesses[grade["source_before"], batch.request, batch.actual, batch.expected].add(
                    grade["expected_factor"]
                )
        assert members == {"local", "shared"}
    assert len(counts) == 8 and set(counts.values()) == {2}
    assert all(families == {"direction", "factor"} for families in modules.values())
    assert witnesses and all(values == {1000, 1024} for values in witnesses.values())


def test_mask_hides_units_and_ratio_on_all_inspected_nodes_and_preserves_grade():
    seed = 25001
    visible, initial, batch = open_case(seed, "b")
    repair = reference_repair(visible, initial)
    masked, other, pair = open_case(seed, "b", masked=True)
    assert pair == batch and other["remaining"] == initial["remaining"]
    assert other["data"]["fixture"] == {"reading": initial["data"]["fixture"]["reading"]}
    for key in ("component", "links", "actual", "expected"):
        assert initial["data"][key] == other["data"][key]
    assert "fine_per_coarse" not in initial["data"]["fixture"]
    for entry in repair["trace"]:
        obs, reward, done, truncated, _ = masked.step(entry["action"])
        actual, expected = obs["data"], entry["observation"]["data"]
        if obs["event"] == "submission":
            assert actual == expected and done and not truncated and reward == 1
            return
        if "contract" in expected:
            assert actual["contract"] is None and expected["contract"]["fine_per_coarse"] in SCALES
        if "quantity" in expected:
            assert actual["quantity"] is None
        assert {k: v for k, v in actual.items() if k not in ("quantity", "contract")} == {
            k: v for k, v in expected.items() if k not in ("quantity", "contract")
        }
    pytest.fail("Missing native submission grade")


def test_wrong_numeric_patch_can_match_report_but_fail_additional_readings_and_wrong_scope():
    for seed in range(25000, 25008):
        env, initial, _ = open_case(seed, "a")
        run = reference_repair(env, initial)
        if run["grade"]["ambiguous_witness"]:
            break
    else:
        pytest.fail("Block contains no ambiguous divisor")
    for member in ("a", "b"):
        env, report, _ = open_case(seed, member)
        run = reference_repair(env, report)
        source = next(
            t["observation"]["data"]
            for t in run["trace"]
            if t["observation"]["data"].get("kind") == "source"
        )
        binding = next(
            t["observation"]["data"]["candidates"]
            for t in run["trace"]
            if "candidates" in t["observation"]["data"]
        )
        action = run["trace"][-1]["action"]
        alternate = next(f for f in run["grade"]["witness_factors"] if f != action["factor"])
        assert (
            converter(source["operation"], alternate)(report["data"]["fixture"]["reading"])
            == report["data"]["expected"]
        )
        other_scope = "shared" if run["scope"] == "local" else "local"
        for wrong in (
            {**action, "factor": alternate},
            {**action, "component": binding[other_scope]},
        ):
            env, _, _ = open_case(seed, member)
            for t in run["trace"][:-1]:
                env.step(t["action"])
            obs, reward, done, truncated, _ = env.step(wrong)
            grade = obs["data"]
            assert obs["event"] == "submission" and done and not truncated and reward == -1
            assert grade["failures"] > 0 and not grade["passed"]
            if wrong["component"] != action["component"]:
                assert grade["siblings_passed"] < grade["siblings"]
                assert grade["sibling_regressions"] == (other_scope == "shared")


@pytest.mark.parametrize("value", [None, False, 0, -1, 100.5, "100"])
def test_factor_is_a_required_positive_integer(value):
    env, initial, _ = open_case(25000, "a")
    run = reference_repair(env, initial)
    env, _, _ = open_case(25000, "a")
    for step in run["trace"][:-1]:
        env.step(step["action"])
    action = {**run["trace"][-1]["action"], "edit": "factor", "factor": value}
    obs, _, done, truncated, _ = env.step(action)
    assert obs["event"] == "error" and done and not truncated
    assert "positive integer" in obs["data"]["message"]


def test_numeric_one_is_a_legal_candidate_and_uncited_records_cannot_verify_a_repair():
    env, initial, _ = open_case(25001, "b")
    run = reference_repair(env, initial)
    for change in ({"edit": "factor", "factor": 1}, {"evidence": []}):
        env, _, _ = open_case(25001, "b")
        for step in run["trace"][:-1]:
            env.step(step["action"])
        obs, _, done, _, _ = env.step({**run["trace"][-1]["action"], **change})
        assert done and obs["event"] == "submission" and not obs["data"]["passed"]
