import json

import pytest

from patchwork_lab.baseline import run_baseline
from patchwork_lab.environment import RepairEnv


def test_trace_is_reproducible_through_the_public_protocol():
    env = RepairEnv(depth=7, leaves=100)
    transcript = run_baseline(env, seed=313)
    assert transcript["success"] and transcript["terminated"] and not transcript["truncated"]
    assert transcript["steps"] == len(transcript["trace"])
    assert transcript == json.loads(json.dumps(transcript))

    initial, info = env.reset(transcript["seed"])
    assert (initial, info) == (transcript["initial"], transcript["initial_info"])
    for entry in transcript["trace"]:
        output = env.step(entry["action"])
        assert output == tuple(
            entry[k] for k in ("observation", "reward", "terminated", "truncated", "info")
        )
    with pytest.raises(RuntimeError):
        env.step({})


@pytest.mark.parametrize("seed", [0, 1, 17, 183])
def test_reference_baseline_solves_default_scale(seed):
    run = run_baseline(RepairEnv(), seed, collect_trace=False)
    assert run["success"]
    assert 4 <= run["steps"] <= 12
    assert run["trace"] == []


def test_budget_counts_invalid_actions_and_reset_reopens_episode():
    env = RepairEnv(leaves=30, budget=2)
    with pytest.raises(RuntimeError):
        env.step({})
    initial, _ = env.reset(14)
    obs, reward, done, truncated, _ = env.step({"type": "inspect", "component": 42})
    assert obs["event"] == "error" and obs["remaining"] == 1
    assert reward < 0 and not (done or truncated)
    obs, _, done, truncated, info = env.step({"type": "inspect", "component": "missing"})
    assert obs["event"] == "error" and truncated and not done and not info["success"]
    with pytest.raises(RuntimeError):
        env.step({})
    assert env.reset(14)[0] == initial


def test_evidence_and_grade_are_independent_and_retries_do_not_mutate_sources():
    env = RepairEnv(leaves=64, budget=40)
    run = run_baseline(env, 9)
    assert run["success"]
    env.reset(9)
    actions = [entry["action"] for entry in run["trace"]]
    submit = actions[-1]
    wrong, *_ = env.step(submit)
    assert wrong["event"] == "submission" and not wrong["data"]["passed"]

    for action in actions[:-1]:
        env.step(action)
    leaf = submit["evidence"][0]
    report_check, *_ = env.step({"type": "check", "component": leaf})
    assert not report_check["data"]["passed"]  # The successful preview was temporary.

    partial, *_ = env.step({**submit, "evidence": [submit["component"]]})
    assert not partial["data"]["passed"]
    original, *_ = env.step({"type": "inspect", "component": submit["component"]})
    kept, *_ = env.step({**submit, "source": original["data"]["source"]})
    assert not kept["data"]["passed"] and kept["data"]["failures"] >= 1
    invalid, *_ = env.step({**submit, "source": "this is not a policy module"})
    assert invalid["event"] == "error"
    final, _, done, truncated, _ = env.step(submit)
    assert done and not truncated and final["data"]["passed"]


def test_success_on_last_step_is_termination():
    required = run_baseline(RepairEnv(leaves=192), 61)["steps"]
    result = run_baseline(RepairEnv(leaves=192, budget=required), 61)
    assert result["terminated"] and not result["truncated"]
    short = run_baseline(RepairEnv(leaves=192, budget=required - 1), 61)
    assert short["truncated"] and not short["terminated"] and not short["success"]


def test_observation_mutation_cannot_change_episode():
    env = RepairEnv(leaves=16)
    initial, _ = env.reset(5)
    leaf = initial["data"]["component"]
    initial["data"]["component"] = "different"
    record, *_ = env.step({"type": "inspect", "component": leaf})
    expected = record["data"]["parent"]
    record["data"]["parent"] = "changed"
    repeated, *_ = env.step({"type": "inspect", "component": leaf})
    assert repeated["data"]["parent"] == expected


@pytest.mark.parametrize("budget", [True, False, 0, -1, 0.5])
def test_budget_is_a_positive_integer(budget):
    with pytest.raises(ValueError):
        RepairEnv(budget=budget)
