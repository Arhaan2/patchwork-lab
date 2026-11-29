"""Localization exposes only measured batch outcomes until an export is selected."""

import re

import pytest

from patchwork_lab import consumer_learning, revision_learning
from patchwork_lab.localization_env import EXPORTS, GROUP_BUDGET, LocalizationEnv
from patchwork_lab.scale_env import ScaleEnv


def check(start, stop):
    return {"type": "check_group", "start": start, "stop": stop}


def select(component):
    return {"type": "select_export", "component": component}


def test_every_export_is_queryable_and_exactly_one_reproduces_the_batch_failure():
    env = LocalizationEnv(group_budget=EXPORTS + 4)
    opening, _ = env.reset(4000)
    data = opening["data"]
    assert set(data) == {"exports", "requested_days", "expected", "actual", "failures"}
    manifest = data["exports"]
    assert len(set(manifest)) == len(manifest) == EXPORTS
    assert all(re.fullmatch(r"export-[0-9a-f]{8}", component) for component in manifest)
    assert data["failures"] == 1 and data["actual"] > data["expected"]
    failed = []
    for index in range(EXPORTS):
        observation, _, done, truncated, _ = env.step(check(index, index + 1))
        assert not done and not truncated
        result = observation["data"]
        assert set(result) == {"start", "stop", "checked", "failed"}
        assert result["start"] == index and result["stop"] == index + 1 and result["checked"] == 1
        if result["failed"]:
            failed.append(index)
    assert len(failed) == 1
    target = failed[0]
    for start, stop in ((0, 500), (500, EXPORTS), (0, EXPORTS), (377, 743)):
        assert env.step(check(start, stop))[0]["data"]["failed"] is (start <= target < stop)
    assert env.step(select(manifest[target]))[0]["data"]["component"] == manifest[target]
    env.reset(4000)
    healthy = manifest[(target + 1) % EXPORTS]
    miss, reward, done, truncated, info = env.step(select(healthy))
    assert reward < 0 and done and not truncated and not info["success"]
    assert miss["event"] == "miss" and miss["data"]["component"] == healthy
    assert miss["data"]["expected"] == miss["data"]["actual"]
    with pytest.raises(RuntimeError):
        env.step(select(manifest[target]))


def test_member_does_not_change_any_localization_observation_and_repair_starts_in_place():
    for seed in (4000, 4001, 4063):
        paths, decisions = [], []
        for member in ("a", "b"):
            environment = LocalizationEnv()
            batch, _ = environment.reset(seed, member)
            path = [batch]
            lo, hi = 0, EXPORTS
            while hi - lo > 1:
                mid = (lo + hi) // 2
                result = environment.step(check(lo, mid))
                path.append(result)
                if result[0]["data"]["failed"]:
                    hi = mid
                else:
                    lo = mid
            paths.append(path)
            selected = batch["data"]["exports"][lo]
            opening, reward, done, truncated, info = environment.step(select(selected))
            assert reward > 0 and not done and not truncated and not info["success"]
            assert info["steps"] == 0 and info["phase"] == "repair"
            assert info["group_checks"] == len(path) - 1 <= GROUP_BUDGET
            original, _ = ScaleEnv().reset(seed, member)
            assert opening == original and opening["data"]["component"] == selected
            investigator = consumer_learning.Investigator(
                revision_learning.empty(consumer_learning.ROWS), "reference"
            )
            repaired = revision_learning.rollout(
                environment, investigator, seed, member, True, initial=opening
            )
            assert repaired["success"] and repaired["route_correct"]
            grade = repaired["trace"][-1]
            assert grade["info"]["steps"] == 9 and grade["info"]["budget"] == 10
            assert grade["info"]["group_checks"] == len(path) - 1
            decisions.append((repaired["scope"], repaired["edit"]))
        assert paths[0] == paths[1]
        assert decisions[0][0] != decisions[1][0] and decisions[0][1] == decisions[1][1]


def test_check_budget_selection_and_reset_do_not_open_an_untested_export():
    env = LocalizationEnv(group_budget=1)
    native, _ = ScaleEnv().reset(4002)
    target = native["data"]["component"]
    opening, _ = env.reset(4002)
    # Changing a returned manifest cannot corrupt the private batch or its reports.
    opening["data"]["exports"].clear()
    interval, _, done, truncated, _ = env.step(check(0, EXPORTS))
    assert interval["remaining"] == 0 and not done and not truncated
    assert env.step(check(0, 1))[3]
    with pytest.raises(RuntimeError):
        env.step(select(target))
    env.reset(4002)
    invalid, _, done, truncated, _ = env.step({"type": "inspect", "component": target})
    assert invalid["event"] == "error" and invalid["remaining"] == 0
    assert not done and not truncated
    report, *_ = env.step(select(target))
    assert report["event"] == "report" and report["remaining"] == 10
    illegal, _, _, _, info = env.step(check(0, 1))
    assert illegal["event"] == "error" and illegal["remaining"] == 9
    assert info["group_checks"] == 1
    assert env.reset(4002)[0]["remaining"] == 1
    _, _, done, truncated, _ = env.step(select("not-an-export"))
    assert done and not truncated


@pytest.mark.parametrize(
    "action",
    [None, [], check(True, 2), check(1, 1), check(-1, 1), check(0, EXPORTS + 1), check(0.5, 2)],
)
def test_malformed_group_actions_consume_budget_without_observations(action):
    env = LocalizationEnv()
    env.reset(4003)
    obs, reward, done, truncated, info = env.step(action)
    assert obs["event"] == "error" and set(obs["data"]) == {"message"}
    assert info["group_checks"] == 1 and obs["remaining"] == GROUP_BUDGET - 1
    assert reward < 0 and not done and not truncated
