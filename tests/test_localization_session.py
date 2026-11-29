"""An external agent can localize and repair using only the JSON Lines protocol."""

import io
import json

import pytest

from patchwork_lab import consumer_learning, revision_learning
from patchwork_lab.__main__ import cli
from patchwork_lab.localization_env import LocalizationEnv


@pytest.mark.parametrize("member", ["a", "b"])
def test_group_checks_and_repair_reproduce_through_cli(member, monkeypatch, capsys):
    seed = 4000
    env = LocalizationEnv()
    opening, _ = env.reset(seed, member=member)
    exports = opening["data"]["exports"]
    lo, hi = 0, len(exports)
    actions = []
    while hi - lo > 1:
        mid = (lo + hi) // 2
        action = {"type": "check_group", "start": lo, "stop": mid}
        checked, _, terminated, truncated, _ = env.step(action)
        assert not terminated and not truncated
        actions.append(action)
        if checked["data"]["failed"]:
            hi = mid
        else:
            lo = mid
    select = {"type": "select_export", "component": exports[lo]}
    report, _, terminated, truncated, _ = env.step(select)
    assert not terminated and not truncated and report["data"]["component"] == exports[lo]
    actions.append(select)
    agent = consumer_learning.Investigator(
        revision_learning.empty(consumer_learning.ROWS), "reference"
    )
    episode = revision_learning.rollout(env, agent, seed, member, True, initial=report)
    actions.extend(step["action"] for step in episode["trace"])

    monkeypatch.setattr("sys.stdin", io.StringIO("".join(json.dumps(a) + "\n" for a in actions)))
    assert cli(["localization", "agent", "--seed", str(seed), "--member", member]) == 0
    first, *responses = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["observation"] == opening
    assert len(responses) == len(actions)
    assert responses[-1]["terminated"] and responses[-1]["info"]["success"]
    for transition, step in zip(responses[-len(episode["trace"]) :], episode["trace"], strict=True):
        assert transition == {k: step[k] for k in transition}
