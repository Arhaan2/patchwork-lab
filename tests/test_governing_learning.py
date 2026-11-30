"""Isolate reward learning, citation provenance, and the released decisions."""

import json
from pathlib import Path

import pytest

from patchwork_lab import factor_learning
from patchwork_lab import governing_learning as learn
from patchwork_lab.factor_env import FactorEnv
from patchwork_lab.factor_study import released
from patchwork_lab.group_choice_env import GroupChoiceEnv
from patchwork_lab.telemetry_env import TelemetryEnv

ROOT = Path(__file__).resolve().parents[1]


def inputs(agent):
    locator, models, directions, _ = released(ROOT)
    raw = (ROOT / f"benchmarks/factor-checkpoints/{agent}.json").read_bytes()
    return models[agent], directions[agent], json.loads(raw), locator


def locate(env_type, seed, member, locator):
    env = env_type()
    observation, _ = env.reset(seed, member=member)
    search = learn.membership_policy.locate(env, observation, locator)
    return env, search["selection"]["observation"]


def test_link_decision_follows_rewards_with_shuffled_ids_and_uses_inspected_operand(monkeypatch):
    model, direction, factor, locator = inputs("frozen")
    native_env = learn.GoverningEnv
    seeds = learn.TRAIN[:4]
    learned = learn.fit(model, direction, factor, locator, seeds)

    class ReversedReward(native_env):
        def step(self, action):
            obs, reward, terminated, truncated, info = super().step(action)
            if action["type"] == "submit":
                reward = -reward
            return obs, reward, terminated, truncated, info

    monkeypatch.setattr(learn, "GoverningEnv", ReversedReward)
    reversed_policy = learn.fit(model, direction, factor, locator, seeds)
    assert learned["row"] == {"same_schema": [4, 4], "different_schema": [4, -4]}
    assert reversed_policy["row"] == {"same_schema": [4, -4], "different_schema": [4, 4]}
    for policy, matches in ((learned, True), (reversed_policy, False)):
        policy = json.loads(json.dumps(policy))
        for options in (
            [{"schema": "z", "component": "0"}, {"schema": "a", "component": "1"}],
            [{"schema": "a", "component": "1"}, {"schema": "z", "component": "0"}],
        ):
            for active in ("z", "a"):
                investigator = learn.GoverningInvestigator(model, direction, factor, policy["row"])
                record = dict(component="c", active_schema=active, contract_options=options)
                choice = investigator.select(record)
                assert (options[choice]["schema"] == active) == matches
        for member in ("a", "b"):
            env, initial = locate(native_env, learn.TRAIN[7], member, locator)
            run = learn.repair(env, initial, model, direction, factor, policy)
            selected = run["governing_decision"]["component"]
            inspected = run["trace"][-2]["observation"]["data"]
            action = run["trace"][-1]["action"]
            assert action["citation"] == inspected["component"] == run["route"][-1] == selected
            assert action["evidence"] == run["route"]
            assert len(run["trace"]) == 10
            assert run["grade"]["citation_correct"] == matches
            assert run["success"] == matches
            assert (
                run["mixed_decision"]["factor_candidates"]["descriptor"]
                == (inspected["contract"]["fine_per_coarse"])
            )


@pytest.mark.parametrize("agent", ["frozen", "fresh"])
def test_previous_suites_preserve_entire_episode_and_parents(agent):
    model, direction, factor, locator = inputs(agent)
    before = [learn.digest(x) for x in (model, direction, factor, locator)]
    policy = learn.fit(model, direction, factor, locator, learn.TRAIN[:1])
    artifact_hash = learn.digest(policy)
    for env_type in (FactorEnv, TelemetryEnv, GroupChoiceEnv):
        env, initial = locate(env_type, 24000, "b", locator)
        previous = factor_learning.repair(env, initial, model, direction, factor)
        env, initial = locate(env_type, 24000, "b", locator)
        assert learn.repair(env, initial, model, direction, factor, policy) == previous
    assert [learn.digest(x) for x in (model, direction, factor, locator)] == before
    assert learn.digest(policy) == artifact_hash
    for seeds in ([], [25000, 25000], [26000]):
        with pytest.raises(ValueError, match="training split"):
            learn.fit(model, direction, factor, locator, seeds)
    with pytest.raises(ValueError, match="frozen factor-edit checkpoint"):
        learn.fit(model, direction, {**factor, "format": "other"}, locator, learn.TRAIN[:1])
