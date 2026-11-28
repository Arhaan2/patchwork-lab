from copy import deepcopy

import pytest

from patchwork_lab.learning import PolicyRng
from patchwork_lab.scope_env import ScopeEnv
from patchwork_lab.scope_learning import (
    BUDGET,
    PROBES,
    SCOPES,
    cases,
    evaluate,
    fit,
    new_table,
    replay,
    run,
)


@pytest.fixture(scope="module")
def checkpoint():
    return fit(layouts=250)


def test_pair_assignment_is_disjoint_and_member_order_varies():
    seen = set()
    for split in ("train", "validation", "test"):
        episodes = cases(250, split)
        first_members = set()
        for (seed_a, a), (seed_b, b) in zip(episodes[::2], episodes[1::2], strict=True):
            assert seed_a == seed_b and seed_a not in seen
            assert {a, b} == set(SCOPES)
            first_members.add(a)
            seen.add(seed_a)
        assert first_members == set(SCOPES)
    assert seen == set(range(250))


def test_training_credits_only_selected_actions():
    table = new_table()
    seed, member = cases(250, "train")[0]
    result = run(seed, member, table, rng=PolicyRng(17))
    expected = new_table()
    expected["probe"][PROBES.index(result["probe"])] = [
        1,
        result["inspection_cents"] + result["terminal_cents"],
    ]
    expected[result["context"]][SCOPES.index(result["scope"])] = [1, result["terminal_cents"]]
    assert table == expected
    for split in ("validation", "test"):
        for member in SCOPES:
            with pytest.raises(ValueError, match="only training layouts"):
                run(cases(250, split)[0][0], member, table, rng=PolicyRng(17))
    assert table == expected


def test_paired_control_and_frozen_policy(checkpoint):
    before = deepcopy(checkpoint)
    outcome = evaluate(checkpoint, include_cases=True)
    assert checkpoint == before
    metrics = outcome["policies"]
    assert metrics["trained"]["both_repaired"] == metrics["trained"]["pairs"] > 0
    assert metrics["trained"]["healthy_regressions"] == 0
    for name in ("shared", "blind", "untrained"):
        assert metrics[name]["both_repaired"] == 0
        assert metrics[name]["verified"] * 2 == metrics[name]["episodes"]
    assert {r["context"] for r in outcome["cases"] if r["policy"] == "blind"} == {"unobserved"}
    assert metrics["trained"] == metrics["reference"]


def test_trace_replays_through_the_same_environment(checkpoint):
    seed = cases(250, "test")[0][0]
    shared, local = replay(checkpoint, seed)["members"]
    assert shared["initial"] == local["initial"]
    assert shared["scope"] == "shared" and local["scope"] == "local"
    for result in (local, shared):
        env = ScopeEnv(budget=BUDGET)
        assert env.reset(seed, result["member"])[0] == result["initial"]
        for transition in result["trace"]:
            assert env.step(transition["action"]) == tuple(
                transition[key]
                for key in ("observation", "reward", "terminated", "truncated", "info")
            )
        assert result["frames"][-1]["source"] == result["trace"][-1]["action"]["source"]
        assert result["frames"][-1]["healthy_regressions"] == 0


def test_malformed_and_incompatible_checkpoints_rejected(checkpoint):
    broken = deepcopy(checkpoint)
    broken["policies"]["trained"]["probe"][0][1] += 5
    with pytest.raises(ValueError, match="reward sums"):
        evaluate(broken)
    with pytest.raises(ValueError, match="incompatible"):
        evaluate({**checkpoint, "format": "legacy"})
    with pytest.raises(ValueError, match="training prefix"):
        evaluate({**checkpoint, "training": {"split": "train", "layouts": 0, "episodes": -1}})
