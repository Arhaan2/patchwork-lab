import json
from itertools import islice

import pytest

from patchwork_lab.corpus import specifications
from patchwork_lab.environment import RepairEnv
from patchwork_lab.learning import ACTIONS, Bandit, PolicyRng, decision_trial, run_policy


def test_every_recorded_arm_matches_live_public_transitions():
    specs = list(specifications(count=12, leaves=64))
    for spec in specs:
        trial = decision_trial(spec)
        assert len(trial["outcomes"]) == len(ACTIONS)
        assert any(arm["success"] for arm in trial["outcomes"])
        for index, outcome in enumerate(trial["outcomes"]):
            forced = Bandit()
            forced.observe(trial["context"], index, 1.0)
            run = run_policy(spec, forced, collect_trace=True)
            assert run["action"] == index == outcome["action"]
            assert run["edit"] == outcome["source"]
            for key in ("steps", "total_reward", "success", "checks", "failures"):
                assert run[key] == outcome[key]
            assert run["submission_reward"] == outcome["reward"]
            assert run["stopped"] == (not outcome["success"])
            assert run["terminated"] == outcome["success"]
            assert not run["truncated"]

            replay = RepairEnv(depth=spec["depth"], leaves=spec["leaves"])
            assert replay.reset(seed=spec["seed"]) == (run["initial"], run["initial_info"])
            for transition in run["trace"]:
                actual = replay.step(transition["action"])
                assert actual == tuple(
                    transition[key]
                    for key in ("observation", "reward", "terminated", "truncated", "info")
                )
            assert run["trace"][-1]["action"]["type"] == "submit"


def test_update_uses_only_chosen_submission_and_frozen_run_does_not_learn():
    train = next(specifications(count=30, split="train"))
    policy = Bandit()
    rng = PolicyRng(17)
    run = run_policy(train, policy, train=True, rng=rng, collect_trace=True)
    row = policy.to_dict()["contexts"][run["context"]]
    assert sum(row["counts"]) == row["counts"][run["action"]] == 1
    assert row["reward_sums"][run["action"]] == round(100 * run["trace"][-1]["reward"])
    assert sum(row["reward_sums"]) == row["reward_sums"][run["action"]]
    assert not (run["success"] and run["stopped"])

    frozen = policy.to_dict()
    state = rng.state
    for split in ("validation", "test"):
        for spec in specifications(count=80, split=split, leaves=64):
            run_policy(spec, policy, rng=rng, epsilon=1.0)
            with pytest.raises(ValueError, match="training-split"):
                run_policy(spec, policy, train=True, rng=rng)
            with pytest.raises(ValueError, match="training-split"):
                run_policy({**spec, "split": "train"}, policy, train=True, rng=rng)
    assert policy.to_dict() == frozen
    assert rng.state == state


def test_no_submission_reward_or_model_update_when_budget_exhausted():
    spec = next(specifications(count=30, split="train"))
    policy = Bandit()
    for budget in (1, decision_trial(spec)["outcomes"][0]["steps"] - 1):
        run = run_policy(spec, policy, epsilon=0, train=True, budget=budget, collect_trace=True)
        assert run["truncated"] and not run["stopped"] and not run["terminated"]
        assert run["submission_reward"] is None
        assert not policy.to_dict()["contexts"]
        assert len(run["trace"]) == budget
        with pytest.raises(ValueError, match="budget"):
            decision_trial(spec, budget=budget)


def test_checkpoint_round_trip_and_validation():
    policy = Bandit()
    context = "retention:same"
    assert policy.choose(context) == 0
    policy.observe(context, 0, -0.05)
    assert policy.choose(context) == 1
    policy.observe(context, 2, 1.0)
    assert policy.choose(context) == 2
    saved = policy.to_dict()
    restored = Bandit.from_dict(json.loads(json.dumps(saved)))
    assert restored.to_dict() == saved
    saved["contexts"][context]["counts"][2] = 7
    assert restored.choose(context) == policy.choose(context) == 2
    with pytest.raises(ValueError):
        Bandit.from_dict(saved)
    for invalid in (None, {"version": True, "contexts": {}}, {"version": 1, "contexts": {"x": {}}}):
        with pytest.raises(ValueError):
            Bandit.from_dict(invalid)


def test_seeded_learning_improves_over_the_identical_untrained_policy():
    specs = list(specifications(count=512, leaves=32))
    train = [s for s in specs if s["split"] == "train"]
    test = [s for s in specs if s["split"] == "test"]
    learned = Bandit()
    rng = PolicyRng(42)
    for spec in islice(train, 120):
        run_policy(spec, learned, train=True, rng=rng)
    frozen = Bandit.from_dict(learned.to_dict())
    before = sum(run_policy(spec, Bandit())["success"] for spec in test)
    after = sum(run_policy(spec, frozen)["success"] for spec in test)
    assert after > before
    assert learned.to_dict() == frozen.to_dict()


def test_rng_portability_and_greedy_ties():
    rng = PolicyRng(0)
    states = []
    for _ in range(4):
        rng.random()
        states.append(rng.state)
    assert states == [1013904223, 1196435762, 3519870697, 2868466484]
    for seed in (-1, 2**32, True):
        with pytest.raises(ValueError):
            PolicyRng(seed)
    for epsilon in (float("nan"), 1.1, -1.0):
        with pytest.raises(ValueError):
            Bandit().choose("review-age:same", epsilon=epsilon, rng=rng)
