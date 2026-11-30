"""Isolate what the source-writing decision learns and what its frozen parents supply."""

import ast
from pathlib import Path

import pytest

from patchwork_lab import factor_learning, governing_learning, membership_policy
from patchwork_lab import source_learning as learn
from patchwork_lab.governing_scale_study import released
from patchwork_lab.scale_study import digest
from patchwork_lab.source_env import SourcePatchEnv

ROOT = Path(__file__).resolve().parents[1]


def selected(seed, member, locator):
    env = SourcePatchEnv()
    initial, _ = env.reset(seed, member=member)
    search = membership_policy.locate(env, initial, locator)
    return env, search["selection"]["observation"]


def test_composed_code_reads_the_module_and_contract():
    original = "OLD_RATIO = 73\n\ndef convert(value):\n    return value * OLD_RATIO\n"
    contract = {"fine_per_coarse": 937}
    assert learn.write_source(original, contract, "contract - input") == (
        "def convert(value):\n    return 937 - value\n"
    )
    code = learn.write_source(original, contract, "input + installed")
    tree = ast.parse(code)
    assert tree.body[0].targets[0].id == "OLD_RATIO"
    assert tree.body[0].value.value == 73
    assert ast.unparse(tree.body[1].body[0]) == "return value + OLD_RATIO"


@pytest.mark.parametrize("agent", ["frozen", "fresh"])
def test_writer_emits_source_with_governing_evidence_without_the_numeric_head(monkeypatch, agent):
    locator, models, governing = released(ROOT)
    parents = (*models[agent], governing[agent])
    before = digest([parents, locator])
    seeds = learn.TRAIN[:8]  # One native reward per expression.
    baseline_env, opened = selected(33001, "b", locator)
    baseline = governing_learning.repair(baseline_env, opened, *parents)

    def forbidden_numeric_edit(self):
        raise AssertionError("Source writing called the frozen numeric editor.")

    monkeypatch.setattr(factor_learning.FactorInvestigator, "select_edit", forbidden_numeric_edit)
    writer = learn.fit(*parents, locator, seeds)
    assert writer["training"]["episodes"] == len(learn.EXPRESSIONS)
    assert writer["scores"]["input // contract"] == [1, 1]
    assert all(row[0] == 1 for row in writer["scores"].values())
    assert all(row[1] == -1 for k, row in writer["scores"].items() if k != "input // contract")
    frozen_writer = digest(writer)
    programs = []
    for member in ("a", "b"):
        env, opened = selected(33001, member, locator)
        run = learn.repair(env, opened, *parents, writer)
        action = run["trace"][-1]["action"]
        selected_contract = run["trace"][-2]["observation"]["data"]
        assert set(action) == {"type", "component", "edit", "source", "citation", "evidence"}
        assert action["edit"] == "source"
        assert action["citation"] == selected_contract["component"] == run["route"][-1]
        assert action["evidence"] == run["route"]
        assert action["source"] == run["grade"]["source_after"]
        assert run["source_decision"]["expression"] == "input // contract"
        assert len(run["trace"]) == 10
        assert run["success"] and run["grade"]["checks"] == 36
        programs.append(action["source"])
        if member == "b":
            assert run["trace"][:-1] == baseline["trace"][:-1]
            assert run["scope"] == baseline["scope"]
            assert action["citation"] == baseline["trace"][-1]["action"]["citation"]
            assert action["source"] != baseline["grade"]["source_after"]
    assert len(set(programs)) == 2
    assert digest(writer) == frozen_writer
    assert digest([parents, locator]) == before


def test_fitting_changes_with_terminal_reward_and_ignores_checkpoint_key_order(monkeypatch):
    locator, models, governing = released(ROOT)
    parents = (*models["frozen"], governing["frozen"])
    seeds = learn.TRAIN[:8]

    class ReversedReward(SourcePatchEnv):
        def step(self, action):
            obs, reward, done, truncated, info = super().step(action)
            return obs, -reward if action["type"] == "submit" else reward, done, truncated, info

    ordinary = learn.fit(*parents, locator, seeds)
    monkeypatch.setattr(learn, "SourcePatchEnv", ReversedReward)
    reversed_writer = learn.fit(*parents, locator, seeds)
    for key, (attempts, total) in ordinary["scores"].items():
        assert reversed_writer["scores"][key] == [attempts, -total]
    decisions = []
    for writer in (ordinary, reversed_writer):
        reordered = {**writer, "scores": dict(reversed(list(writer["scores"].items())))}
        env, opened = selected(33002, "a", locator)
        run = learn.repair(env, opened, *parents, reordered)
        decisions.append(run["source_decision"]["expression"])
        assert run["success"] == (writer is ordinary)
    assert decisions[0] != decisions[1]
    with pytest.raises(ValueError, match="training split"):
        learn.fit(*parents, locator, [33000])
    with pytest.raises(ValueError, match="source writer"):
        env, opened = selected(33002, "b", locator)
        learn.repair(env, opened, *models["fresh"], governing["fresh"], ordinary)
