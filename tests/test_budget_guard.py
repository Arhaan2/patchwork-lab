"""Verify that a batch check preserves enough binary outcomes to isolate one export."""

import pytest

from patchwork_lab import group_choice_study as study
from patchwork_lab.group_choice_env import GroupChoiceEnv


def options(sizes):
    return {name: {"label": name, "tested": list(range(size))} for name, size in sizes.items()}


@pytest.mark.parametrize("preferred_size", [487, 513])
def test_ranked_safe_cohort_can_replace_an_unsafe_favorite_on_either_branch(preferred_size):
    menu = options({"revision": preferred_size, "schedule": 488, "half": 500})
    guard = study.budget_guard(list(menu), menu, 1000, 10)
    assert guard["rejected"]
    assert guard["preferred"]["group"] == "revision"
    assert guard["capacity"] == 512
    assert guard["chosen"] == dict(
        group="schedule", label="schedule", if_failed=488, if_healthy=512
    )


@pytest.mark.parametrize("size", [488, 512])
def test_use_the_trained_favorite_at_either_exact_capacity_boundary(size):
    menu = options({"revision": size, "half": 500})
    guard = study.budget_guard(list(menu), menu, 1000, 10)
    assert guard["chosen"] == guard["preferred"]
    assert guard["chosen"]["group"] == "revision"
    assert guard["rejected"] is False


def test_final_check_and_insufficient_budget():
    menu = options({"half": 1})
    assert study.budget_guard(["half"], menu, 2, 1)["capacity"] == 1
    with pytest.raises(ValueError, match="remaining budget"):
        study.budget_guard(["half"], menu, 3, 1)


def test_guard_explains_the_first_public_check_and_maintains_the_bound_to_selection():
    env = GroupChoiceEnv()
    opening, _ = env.reset(8000)
    path = study.locate(env, opening, study.fit_locator(), "budget_aware")
    first = path["checks"][0]["guard"]
    assert first["rejected"]
    assert (first["preferred"]["group"], first["preferred"]["if_healthy"]) == ("revision", 904)
    assert (first["chosen"]["group"], first["chosen"]["if_healthy"]) == ("half", 500)
    for index, step in enumerate(path["checks"]):
        decision = step["guard"]
        chosen = decision["chosen"]
        assert decision["checks_left"] == 10 - index
        assert decision["capacity"] == 2 ** (9 - index)
        assert max(chosen["if_failed"], chosen["if_healthy"]) <= decision["capacity"]
        assert chosen["group"] == step["action"]["group"]
        retained_size = (
            chosen["if_failed"] if step["observation"]["data"]["failed"] else chosen["if_healthy"]
        )
        assert retained_size == len(step["retained"])
    assert path["located"] and path["remaining"] == [path["export"]]
