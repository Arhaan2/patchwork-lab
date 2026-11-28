import json

import pytest

from patchwork_lab.__main__ import cli
from patchwork_lab.corpus import specifications


def test_checkpoint_trains_once_and_scores_frozen_on_the_matching_holdout(tmp_path, capsys):
    checkpoint = tmp_path / "saved" / "policy.json"
    output = tmp_path / "score.json"
    args = ["train", "--count", "96", "--leaves", "32", "--output", str(checkpoint)]
    assert cli(args) == 0
    first = checkpoint.read_bytes()
    assert cli(args) == 0 and checkpoint.read_bytes() == first
    policy = json.loads(first)
    training = list(specifications(count=96, leaves=32, split="train"))
    assert policy["training"]["episodes"] == len(training)
    assert policy["validation_curve"][-1]["episodes_seen"] == len(training)
    assert sum(sum(row["counts"]) for row in policy["policy"]["contexts"].values()) == len(training)
    for split in ("validation", "test"):
        expected = list(specifications(count=96, leaves=32, split=split))
        assert (
            cli(
                [
                    "evaluate",
                    "--checkpoint",
                    str(checkpoint),
                    "--split",
                    split,
                    "--cases",
                    "--output",
                    str(output),
                ]
            )
            == 0
        )
        score = json.loads(output.read_text())
        assert [case["seed"] for case in score["cases"]] == [spec["seed"] for spec in expected]
        for name, summary in score["policies"].items():
            assert summary["verified"] == sum(case[name] for case in score["cases"])
            assert summary["episodes"] == len(expected)
        assert checkpoint.read_bytes() == first
    capsys.readouterr()
    case = score["cases"][0]
    exitcode = cli(
        [
            "rollout",
            "--checkpoint",
            str(checkpoint),
            "--seed",
            str(case["seed"]),
            "--format",
            "json",
        ]
    )
    episode = json.loads(capsys.readouterr().out)
    assert episode["success"] == case["trained"]
    assert exitcode == int(not episode["success"])
    assert episode["trace"][-1]["action"]["type"] == "submit"
    assert episode["initial"]["data"]["depth"] == case["depth"]


def test_checkpoint_errors_do_not_clobber_the_input(tmp_path):
    model = tmp_path / "model.json"
    model.write_text('{"version":999}')
    with pytest.raises(SystemExit) as err:
        cli(["evaluate", "--checkpoint", str(model), "--output", str(model)])
    assert err.value.code == 2
    assert model.read_text() == '{"version":999}'
    with pytest.raises(SystemExit) as err:
        cli(["evaluate", "--checkpoint", str(model)])
    assert err.value.code == 2
