"""A pipe client can replay a scaled pair using the published action interface."""

import io
import json

import pytest

from patchwork_lab.__main__ import cli
from patchwork_lab.consumer_learning import ROWS, Investigator
from patchwork_lab.revision_learning import empty, rollout
from patchwork_lab.scale_env import ScaleEnv


@pytest.mark.parametrize("member", ["a", "b"])
def test_scaled_jsonl_matches_in_process_episode(member, monkeypatch, capsys):
    seed = 2500
    episode = rollout(ScaleEnv(), Investigator(empty(ROWS), "reference"), seed, member, True)
    commands = "".join(json.dumps(step["action"]) + "\n" for step in episode["trace"])
    monkeypatch.setattr("sys.stdin", io.StringIO(commands))
    assert cli(["scale", "agent", "--seed", str(seed), "--member", member]) == 0
    opening, *observed = map(json.loads, capsys.readouterr().out.splitlines())
    assert opening["observation"] == episode["initial"]
    assert opening["info"]["budget"] == 10
    for response, expected in zip(observed, episode["trace"], strict=True):
        assert response == {key: expected[key] for key in response}
    assert observed[-1]["info"]["success"]
