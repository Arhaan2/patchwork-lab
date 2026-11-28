"""Check a frozen investigator against the JSON Lines interface an external agent sees."""

import io
import json
import sys

import pytest

from patchwork_lab.__main__ import cli


def test_four_case_checkpoint_and_replay_round_trip(tmp_path, monkeypatch, capsys):
    checkpoint = tmp_path / "policy.json"
    output = tmp_path / "result.json"
    assert cli(["trace", "train", "--layouts", "96", "--output", str(checkpoint)]) == 0
    original = checkpoint.read_bytes()
    capsys.readouterr()
    model_args = ["--checkpoint", str(checkpoint)]
    for split in ("validation", "test"):
        assert (
            cli(
                [
                    "trace",
                    "evaluate",
                    *model_args,
                    "--split",
                    split,
                    "--cases",
                    "--output",
                    str(output),
                ]
            )
            == 0
        )
        score = json.loads(output.read_bytes())
        assert score["split"] == split and score["cases"]

    assert cli(["trace", "replay", *model_args, "--seed", "27"]) == 0
    quartet = json.loads(capsys.readouterr().out)["members"]
    assert {case["member"] for case in quartet} == {
        "shared-threshold",
        "local-threshold",
        "shared-bound",
        "local-bound",
    }
    for case in quartet:
        actions = "".join(json.dumps(step["action"]) + "\n" for step in case["trace"])
        monkeypatch.setattr(sys, "stdin", io.StringIO(actions))
        assert cli(["trace", "agent", "--seed", "27", "--member", case["member"]]) == 0
        opening, *response = map(json.loads, capsys.readouterr().out.splitlines())
        assert opening["observation"] == quartet[0]["initial"] == case["initial"]
        assert len(response) == len(case["trace"])
        for actual, recorded in zip(response, case["trace"], strict=True):
            assert actual == {key: recorded[key] for key in actual}
    assert original == checkpoint.read_bytes()


def test_trace_cli_rejects_foreign_checkpoints_and_protects_its_input(tmp_path):
    model = tmp_path / "policy.json"
    model.write_text('{"format": "patchwork-scope-investigator-v1"}')
    original = model.read_bytes()
    for extra in ([], ["--output", str(model)]):
        with pytest.raises(SystemExit) as exc:
            cli(["trace", "evaluate", "--checkpoint", str(model), *extra])
        assert exc.value.code == 2
    assert model.read_bytes() == original


def test_trace_cli_can_freeze_a_browser_length_training_prefix(tmp_path):
    file = tmp_path / "partial.json"
    for episodes in (0, 16):
        assert (
            cli(
                [
                    "trace",
                    "train",
                    "--layouts",
                    "96",
                    "--episodes",
                    str(episodes),
                    "--output",
                    str(file),
                ]
            )
            == 0
        )
        assert json.loads(file.read_bytes())["training"]["episodes"] == episodes
