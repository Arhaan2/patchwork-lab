"""Check which parameters learn from terminal rewards and how frozen retention edits are used."""

import json
from pathlib import Path

import pytest

from patchwork_lab import telemetry_edit as edit
from patchwork_lab import transfer_study as transfer
from patchwork_lab.group_choice_env import GroupChoiceEnv

ROOT = Path(__file__).resolve().parents[1]


def test_only_native_edit_rewards_affect_the_portable_adapter(monkeypatch):
    locator, models, _ = transfer.frozen_inputs(ROOT)
    model = models["frozen"]
    original = edit.digest(model)
    seeds = edit.TRAIN[:12]
    adapter = edit.fit(model, locator, seeds)
    run = edit.run_repair

    def reverse_reward(env, initial, investigator):
        episode = run(env, initial, investigator)
        episode["trace"][-1]["reward"] *= -1
        return episode

    # The same operations, examples and graders expose any leaked "correct edit" label.
    monkeypatch.setattr(edit, "run_repair", reverse_reward)
    reversed_adapter = edit.fit(model, locator, seeds)
    assert edit.digest(model) == original == adapter["base_checkpoint_sha256"]
    assert adapter["training"]["episodes"] == len(seeds) * 2
    assert set(adapter["rows"]) == {"edit:multiply", "edit:divide"}
    assert set(adapter["rows"]).isdisjoint(model["policy"])
    for key, row in adapter["rows"].items():
        assert all(count > 0 for count, _ in row)
        assert row[0][0] == row[1][0]
        assert reversed_adapter["rows"][key] == [[count, -total] for count, total in row]
        policies = [edit.EditInvestigator(model, a["rows"]) for a in (adapter, reversed_adapter)]
        for policy in policies:
            policy.source = dict(operation=key.split(":")[1], available_edits=adapter["actions"])
        assert policies[0].select_edit() != policies[1].select_edit()


@pytest.mark.parametrize("agent", ["frozen", "fresh"])
def test_restored_adapter_preserves_every_retention_action_and_telemetry_scope(agent):
    locator, models, _ = transfer.frozen_inputs(ROOT)
    model = models[agent]
    adapter = json.loads(json.dumps(edit.fit(model, locator, edit.TRAIN[:12])))
    before = edit.digest(adapter)
    for env_type in (GroupChoiceEnv, edit.TelemetryEnv):
        seed = 20789
        env = env_type()
        opening, _ = env.reset(seed, member="a")
        search = edit.membership_policy.locate(env, opening, locator)
        for member in ("a", "b"):
            native, report = edit.handoff(seed, member, search, env_type=env_type)
            baseline = transfer.frozen_repair(native, report, model)
            native, report = edit.handoff(seed, member, search, env_type=env_type)
            learned = edit.repair(native, report, model, adapter)
            if env_type is GroupChoiceEnv:
                assert learned == baseline
            else:
                assert learned["trace"][:-1] == baseline["trace"]
                assert learned["policy_decisions"][:-1] == baseline["policy_decisions"]
                assert learned["scope"] == baseline["scope"]
                assert learned["success"] and not baseline["submitted"]
    assert edit.digest(adapter) == before


def test_fit_rejects_held_out_or_duplicate_layouts_and_swapped_base():
    locator, models, _ = transfer.frozen_inputs(ROOT)
    for seeds in ([], [20000, 20000], [20000, 19000], [21000], [22000]):
        with pytest.raises(ValueError, match="training split"):
            edit.fit(models["frozen"], locator, seeds)
    adapter = edit.fit(models["fresh"], locator, edit.TRAIN[:1])
    with pytest.raises(ValueError, match="incompatible"):
        edit.repair(None, None, models["frozen"], adapter)
