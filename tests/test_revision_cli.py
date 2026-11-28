"""An external agent can reproduce the paired recording from its frozen checkpoint."""

import io
import json
import sys

from patchwork_lab.__main__ import cli


def test_revision_cli_replays_both_members_through_raw_environment(tmp_path, monkeypatch, capsys):
    policy = tmp_path / "checkpoint.json"
    assert cli(["revision", "train", "--output", str(policy)]) == 0
    original = policy.read_bytes()
    capsys.readouterr()

    assert cli(["revision", "replay", "--checkpoint", str(policy), "--seed", "27"]) == 0
    cases = json.loads(capsys.readouterr().out)["members"]
    assert {case["member"] for case in cases} == {"a", "b"}
    assert cases[0]["initial"] == cases[1]["initial"]
    actions = [[step["action"] for step in case["trace"]] for case in cases]
    assert actions[0][0] == actions[1][0] and actions[0][1] != actions[1][1]
    for case, chosen in zip(cases, actions, strict=True):
        monkeypatch.setattr(
            sys, "stdin", io.StringIO("".join(json.dumps(a) + "\n" for a in chosen))
        )
        assert cli(["revision", "agent", "--seed", "27", "--member", case["member"]]) == 0
        opening, *responses = map(json.loads, capsys.readouterr().out.splitlines())
        assert opening["observation"] == case["initial"]
        for response, step in zip(responses, case["trace"], strict=True):
            assert response == {key: step[key] for key in response}
    assert original == policy.read_bytes()


def test_revision_cli_can_freeze_and_score_a_partial_policy(tmp_path):
    policy = tmp_path / "checkpoint.json"
    assert cli(["revision", "train", "--episodes", "16", "--output", str(policy)]) == 0
    original = policy.read_bytes()
    assert json.loads(original)["training"]["episodes"] == 16
    report = tmp_path / "validation.json"
    assert (
        cli(
            [
                "revision",
                "evaluate",
                "--checkpoint",
                str(policy),
                "--split",
                "validation",
                "--cases",
                "--output",
                str(report),
            ]
        )
        == 0
    )
    score = json.loads(report.read_bytes())
    assert score["split"] == "validation" and score["cases"]
    assert original == policy.read_bytes()
