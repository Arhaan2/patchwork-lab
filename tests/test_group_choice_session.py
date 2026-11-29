"""A JSON Lines client sees the same menus, group outcomes and repair as an in-process agent."""

import io
import json

from patchwork_lab import consumer_learning, revision_learning
from patchwork_lab.__main__ import cli
from patchwork_lab.group_choice_env import GroupChoiceEnv


def test_group_choice_public_session(monkeypatch, capsys):
    env = GroupChoiceEnv()
    seed, member = 8000, "b"
    opening, _ = env.reset(seed, member=member)
    current = opening
    steps = []
    while len(current["data"]["candidates"]) > 1:
        action = {"type": "check_group", "group": "half"}
        current, *rest = env.step(action)
        steps.append((action, current, *rest))
    select = {"type": "select_export", "component": current["data"]["candidates"][0]}
    report, *rest = env.step(select)
    steps.append((select, report, *rest))
    policy = consumer_learning.Investigator(
        revision_learning.empty(consumer_learning.ROWS), "reference"
    )
    run = revision_learning.rollout(env, policy, seed, member, True, initial=report)
    actions = [s[0] for s in steps] + [s["action"] for s in run["trace"]]
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(json.dumps(a) + "\n" for a in actions)))
    assert cli(["group-choice", "agent", "--seed", str(seed), "--member", member]) == 0
    first, *actual = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["observation"] == opening
    for row, (_, obs, reward, terminated, truncated, info) in zip(
        actual[: len(steps)], steps, strict=True
    ):
        assert row == dict(
            observation=obs, reward=reward, terminated=terminated, truncated=truncated, info=info
        )
    for row, recorded in zip(actual[len(steps) :], run["trace"], strict=True):
        assert row == {key: recorded[key] for key in row}
    assert actual[-1]["info"]["success"]
