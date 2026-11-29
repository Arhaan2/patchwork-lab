"""Independent batch measurements and public memberships define every available group test."""

import pytest

from patchwork_lab.group_choice_env import GroupChoiceEnv
from patchwork_lab.localization_env import LocalizationEnv


def measure_target(seed):
    env = LocalizationEnv()
    opening, _ = env.reset(seed)
    exports = opening["data"]["exports"]
    lo, hi = 0, len(exports)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        check = env.step({"type": "check_group", "start": lo, "stop": mid})[0]
        if check["data"]["failed"]:
            hi = mid
        else:
            lo = mid
    return exports[lo]


def check(group):
    return {"type": "check_group", "group": group}


def select(export):
    return {"type": "select_export", "component": export}


def test_named_checks_test_actual_members_and_publish_only_informative_choices():
    for seed in range(9000, 9024):
        env = GroupChoiceEnv()
        target = measure_target(seed)
        opening, info = env.reset(seed)
        public = opening["data"]
        manifest = public["exports"]
        assert public["candidates"] == manifest and len(set(manifest)) == 1000
        assert info["group_budget"] == info["repair_budget"] == 10
        assert set(public["clue"]) == {"signal", "label"}
        for ids in public["cohorts"].values():
            membership = set(ids)
            assert ids == [e for e in manifest if e in membership]
        for start in ["half", "revision", "schedule"]:
            state = env.reset(seed)[0]["data"]
            for depth in range(10):
                ids = state["candidates"]
                if len(ids) == 1:
                    break
                memberships = {"half": set(ids[: len(ids) // 2])}
                for name, cohort in public["cohorts"].items():
                    subset = set(cohort).intersection(ids)
                    if subset and len(subset) < len(ids) and subset not in memberships.values():
                        memberships[name] = subset
                assert {o["group"]: o["count"] for o in state["options"]} == {
                    group: len(members) for group, members in memberships.items()
                }
                group = "half" if depth else start
                tested = memberships[group]
                obs, _, done, trunc, _ = env.step(check(group))
                assert not done and not trunc and obs["event"] == "group_check"
                state = obs["data"]
                assert state["failed"] is (target in tested)
                assert state["checked"] == len(tested)
                assert state["candidates"] == [e for e in ids if (e in tested) == state["failed"]]
            assert target in state["candidates"] and state["options"] == []
            repair, _, _, _, info = env.step(select(target))
            assert repair["data"]["component"] == target and info["phase"] == "repair"
            assert info["steps"] == 0 and repair["remaining"] == 10


def test_clues_can_be_relevant_incidental_or_absent_and_cannot_reveal_the_target():
    outcomes = set()
    for seed in range(9300, 9364):
        observation, _ = GroupChoiceEnv().reset(seed)
        data = observation["data"]
        signal = data["clue"]["signal"]
        target = measure_target(seed)
        assert target not in data["clue"]["label"]
        outcomes.add((signal, None if signal == "none" else target in data["cohorts"][signal]))
    assert outcomes == {
        ("none", None),
        ("revision", True),
        ("revision", False),
        ("schedule", True),
        ("schedule", False),
    }


def test_both_members_share_the_same_search_and_cannot_bypass_budgets():
    seed = 9400
    env = GroupChoiceEnv(group_budget=1)
    opening, _ = env.reset(seed, "a")
    expected = env.step(check("revision"))
    assert expected[0]["remaining"] == 0 and expected[0]["data"]["options"] == []
    assert env.step(check("half"))[3]
    other, _ = env.reset(seed, "b")
    assert other == opening
    assert env.step(check("revision")) == expected
    missed = next(
        e for e in opening["data"]["exports"] if e not in expected[0]["data"]["candidates"]
    )
    result, _, terminated, truncated, _ = env.step(select(missed))
    assert result["event"] == "miss" and terminated and not truncated
    with pytest.raises(RuntimeError):
        env.step(select(measure_target(seed)))
    env.reset(seed)
    invalid, _, _, _, stats = env.step({"type": "check_group", "start": 0, "stop": 1})
    assert invalid["event"] == "error" and stats["group_checks"] == 1
    env.reset(seed)
    assert env.step(check("unknown"))[0]["event"] == "error"


def test_mutating_public_lists_cannot_change_other_policies_checks():
    env = GroupChoiceEnv()
    other = GroupChoiceEnv()
    public = env.reset(9510)[0]["data"]
    other.reset(9510)
    public["cohorts"]["revision"].clear()
    public["candidates"].reverse()
    public["options"].clear()
    public["clue"]["signal"] = "none"
    assert env.step(check("revision")) == other.step(check("revision"))
