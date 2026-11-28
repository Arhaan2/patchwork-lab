"""Check the investigator through the same commands used by standalone agents."""

import io
import json
import sys

import pytest

from patchwork_lab.__main__ import cli


def test_scope_cli_trains_scores_and_replays_a_frozen_policy(tmp_path, capsys):
    model = tmp_path / "nested" / "policy.json"
    result = tmp_path / "score.json"
    assert cli(["scope", "train", "--layouts", "96", "--output", str(model)]) == 0
    original = model.read_bytes()
    assert json.loads(capsys.readouterr().out)["checkpoint"] == str(model)
    checkpoint = ["--checkpoint", str(model)]
    assert cli(["scope", "evaluate", *checkpoint, "--cases", "--output", str(result)]) == 0
    assert json.loads(result.read_bytes())["cases"]
    assert cli(["scope", "replay", *checkpoint, "--seed", "17"]) == 0
    pair = json.loads(capsys.readouterr().out)
    assert pair["seed"] == 17
    first, second = pair["members"]
    assert first["initial"] == second["initial"]
    assert first["trace"] and second["trace"]
    assert model.read_bytes() == original
    for command in (["evaluate"], ["replay", "--seed", "17"]):
        with pytest.raises(SystemExit) as err:
            cli(["scope", *command, *checkpoint, "--output", str(model)])
        assert err.value.code == 2
    assert model.read_bytes() == original


def test_scope_agent_protocol_conceals_the_member_and_charges_invalid_actions(monkeypatch, capsys):
    openings = []
    for member in ("local", "shared"):
        monkeypatch.setattr(sys, "stdin", io.StringIO("null\n"))
        assert cli(["scope", "agent", "--seed", "17", "--member", member]) == 0
        opening, invalid = map(json.loads, capsys.readouterr().out.splitlines())
        openings.append(opening)
        assert invalid["observation"]["remaining"] == opening["observation"]["remaining"] - 1
        assert invalid["reward"] < 0
    assert openings[0] == openings[1]
