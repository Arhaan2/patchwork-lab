"""Check that terminal feedback controls both edit type and numeric operand selection."""

import json
from pathlib import Path

import pytest

from patchwork_lab import factor_learning as learn
from patchwork_lab import telemetry_edit
from patchwork_lab.group_choice_env import GroupChoiceEnv
from patchwork_lab.telemetry_env import TelemetryEnv
from patchwork_lab.transfer_study import frozen_inputs

ROOT = Path(__file__).resolve().parents[1]


def released(agent):
    locator, models, _ = frozen_inputs(ROOT)
    direction = json.loads((ROOT / "benchmarks/edit-checkpoints" / f"{agent}.json").read_text())
    return models[agent], direction, locator


def decide(model, direction, policy, contract, expected):
    investigator = learn.FactorInvestigator(model, direction, policy["rows"])
    investigator.source = dict(
        operation="divide", factor=100, factor_edit="factor", available_edits=direction["actions"]
    )
    investigator.contract = contract
    investigator.witness = 2301, expected
    return investigator.select_edit(), investigator.mixed_decision


def test_learner_changes_repair_type_and_operand_when_training_rewards_change(monkeypatch):
    model, direction, locator = released("frozen")
    seeds = learn.TRAIN[:64]
    standard = learn.fit(model, direction, locator, seeds)
    run_native = learn.run_repair

    def reward_reinstall(env, opening, investigator):
        episode = run_native(env, opening, investigator)
        terminal = episode["trace"][-1]
        action = terminal["action"]
        reinstall = action["edit"] == "factor" and action["factor"] == investigator.source["factor"]
        terminal["reward"] = 1 if reinstall else -1
        return episode

    monkeypatch.setattr(learn, "run_repair", reward_reinstall)
    alternate = learn.fit(model, direction, locator, seeds)
    assert standard["training"]["visible_episodes"] == standard["training"]["masked_episodes"] == 64
    assert standard["training"]["episodes"] == 128
    assert learn.digest(model) == standard["base_checkpoint_sha256"]
    assert learn.digest(direction) == standard["direction_checkpoint_sha256"]
    for key, row in standard["rows"].items():
        assert all(n > 0 for n, reward in row.values())
        assert {k: v[0] for k, v in row.items()} == {
            k: v[0] for k, v in alternate["rows"][key].items()
        }

    same_scale = {"fine_per_coarse": 100}
    diff_scale = {"fine_per_coarse": 1024}
    assert decide(model, direction, standard, same_scale, 230100)[0] == "multiply"
    assert decide(model, direction, alternate, same_scale, 230100)[0] == {
        "edit": "factor",
        "factor": 100,
    }
    assert decide(model, direction, standard, diff_scale, 2)[0] == {
        "edit": "factor",
        "factor": 1024,
    }
    assert decide(model, direction, alternate, diff_scale, 2)[0] == {
        "edit": "factor",
        "factor": 100,
    }
    before = learn.digest(standard)
    _, blind = decide(model, direction, standard, None, 2)
    assert blind["context"] == "witness:direction_differs"
    assert "descriptor" not in blind["factor_candidates"]
    assert blind["factor_candidates"]["witness_lower"] == 768
    assert blind["factor_candidates"]["witness_upper"] == 1150
    assert learn.digest(standard) == before


def test_witness_estimates_represent_rounding_and_zero_output():
    lo, hi = learn.witness_estimates("divide", 2301, 2)
    assert all(2301 // x == 2 for x in range(lo, hi + 1))
    assert 2301 // (lo - 1) != 2 and 2301 // (hi + 1) != 2
    assert learn.witness_estimates("divide", 12, 0) == (13, 13)
    assert learn.witness_estimates("multiply", 132, 132000) == (1000, 1000)


@pytest.mark.parametrize("agent", ["frozen", "fresh"])
def test_mixed_adapter_delegates_before_changing_any_legacy_decision(agent):
    model, direction, locator = released(agent)
    mixed = json.loads(json.dumps(learn.fit(model, direction, locator, learn.TRAIN[:1])))
    previous = learn.digest(mixed)

    def open_member(env_type):
        env = env_type()
        opening, _ = env.reset(21000, member="b")
        search = learn.membership_policy.locate(env, opening, locator)
        return env, search["selection"]["observation"]

    for env_type in (TelemetryEnv, GroupChoiceEnv):
        env, initial = open_member(env_type)
        baseline = telemetry_edit.repair(env, initial, model, direction)
        env, initial = open_member(env_type)
        assert learn.repair(env, initial, model, direction, mixed) == baseline
    assert learn.digest(mixed) == previous
    for forbidden in ([], [23000, 23000], [24000]):
        with pytest.raises(ValueError, match="training split"):
            learn.fit(model, direction, locator, forbidden)
