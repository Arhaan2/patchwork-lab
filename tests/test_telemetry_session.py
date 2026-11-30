"""Replay an external agent's complete telemetry episode through the public JSON Lines CLI."""

import io
import json

import pytest

from patchwork_lab.__main__ import cli
from patchwork_lab.telemetry_env import TelemetryEnv


@pytest.mark.parametrize("submit_repair", [False, True])
def test_telemetry_session_returns_native_transitions(monkeypatch, capsys, submit_repair):
    env = TelemetryEnv()
    opening, info = env.reset(19000, member="a")
    actions = []
    expected = []

    def step(action):
        actions.append(action)
        obs, reward, terminated, truncated, info = env.step(action)
        expected.append(
            dict(
                observation=obs,
                reward=reward,
                terminated=terminated,
                truncated=truncated,
                info=info,
            )
        )
        return obs["data"]

    batch = opening["data"]
    while len(batch["candidates"]) > 1:
        batch = step({"type": "check_group", "group": "half"})
    report = step({"type": "select_export", "component": batch["candidates"][0]})
    record = report
    route, records = [], {}
    while record["links"]:
        records[record["kind"]] = record
        if record["kind"] == "source":
            link = next(
                link for link in record["links"] if link["effective_rule"] == record["component"]
            )
        else:
            link = next(link for link in record["links"] if link["key"] == record["selector"])
        route.append(link["component"])
        record = step({"type": "inspect", "component": route[-1]})
    if submit_repair:
        scope = "shared" if record["expected"] == report["expected"] else "local"
        edit = "divide" if records["source"]["operation"] == "multiply" else "multiply"
        step(
            dict(
                type="submit",
                component=records["binding"]["candidates"][scope],
                edit=edit,
                evidence=route,
            )
        )
    else:
        step(dict(type="abstain", evidence=route))
    assert expected[-1]["terminated"] and expected[-1]["info"]["success"] is submit_repair

    payload = "".join(json.dumps(action) + "\n" for action in actions)
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    assert cli(["telemetry", "agent", "--seed", "19000", "--member", "a"]) == 0
    first, *observed = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["observation"] == opening and first["info"] == info
    assert observed == expected
