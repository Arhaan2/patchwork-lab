"""Evidence that source strategies learn from grades and only see public repository tools."""

import ast
from pathlib import Path

import pytest

from patchwork_lab import grant_policy as policy

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("agent", ["frozen", "fresh"])
def test_reward_fits_reproducible_source_strategy_and_hint_changes_evidence(agent):
    fitted = policy.train(agent, range(40000, 40004), ROOT)
    assert policy.train(agent, range(40000, 40004), ROOT) == fitted
    assert fitted["training"]["episodes"] == 8
    assert fitted["parent_sha256"] == policy.PARENTS[agent]
    assert {row["trials"] for row in fitted["scores"].values()} == {2}
    assert fitted["strategy"] == "omit_an_input/more_inputs"
    for member in ("a", "b"):
        # Exercise a new layout without using the study's held-out split.
        blind = policy.rollout(fitted, 40012, member, split="train")
        hinted = policy.rollout(fitted, 40012, member, file_hint=True, split="train")
        assert blind["success"] and hinted["success"]
        assert blind["patch"] == hinted["patch"]
        assert blind["path"] == hinted["hint"] and blind["hint"] is None
        assert blind["report"] == hinted["report"]
        assert 0 < hinted["actions"] < blind["actions"] <= policy.BUDGET
        assert any(step["action"] == "route" for step in blind["steps"])
        assert any(step["action"] == "reference" for step in hinted["steps"])
        assert hinted["grade"]["checks"]["healthy_endpoints"]["passed"] == 999


def test_outcomes_determine_strategy_and_training_rejects_test_seeds(monkeypatch):
    def reward_first(checkpoint, seed, member, file_hint, split, strategy):
        assert not file_hint and split == "train"
        return {"success": strategy == policy.STRATEGIES[0]}

    monkeypatch.setattr(policy, "_episode", reward_first)
    assert policy.train("fresh", range(40000, 40004), ROOT)["strategy"] == policy.STRATEGIES[0]
    with pytest.raises(ValueError, match="training split"):
        policy.train("fresh", [41000], ROOT)


def test_source_navigation_follows_called_alias_and_ignores_unreferenced_import():
    fn = ast.parse(
        "def project(x):\n"
        "    from app.grants.one import parse as active\n"
        "    from app.grants.two import parse\n"
        "    return active(x)\n"
    ).body[0]
    assert policy._imports(fn) == [("app/grants/one.py", "parse")]
