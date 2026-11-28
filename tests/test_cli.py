import io
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pytest

from patchwork_lab.__main__ import cli
from patchwork_lab.corpus import SPLITS, json_line, specifications

PROJECT = Path(__file__).resolve().parents[1]


def test_partitions_do_not_change_when_window_grows():
    records = list(specifications(0, 3000))
    counts = Counter(row["split"] for row in records)
    assert sum(counts.values()) == len({row["seed"] for row in records}) == 3000
    assert set(counts) == set(SPLITS)
    assert set(row["depth"] for row in records) == {7, 8}
    manifest = "".join(json_line(row) + "\n" for row in records)
    assert (PROJECT / "corpus" / "episodes-v1.jsonl").read_text() == manifest
    verified = json.loads((PROJECT / "benchmarks" / "reference-v1.json").read_text())
    assert verified["manifest_sha256"] == sha256(manifest.encode()).hexdigest()
    for split in SPLITS:
        assert list(specifications(120, 600, split=split)) == [
            row for row in records[120:720] if row["split"] == split
        ]


def test_benchmark_grades_exported_manifest(capsys):
    common = ["--count", "8", "--leaves", "16"]
    assert cli(["manifest", *common]) == 0
    manifest = capsys.readouterr().out
    assert cli(["benchmark", *common]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["episodes"] == result["repairs_verified"] == 8
    assert result["manifest_sha256"] == sha256(manifest.encode()).hexdigest()
    assert cli(["benchmark", *common, "--budget", "1"]) == 1
    incomplete = json.loads(capsys.readouterr().out)
    assert incomplete["unsolved"] == 8


def test_replay_contains_source_and_verified_verdict(capsys):
    assert cli(["demo", "--seed", "17", "--format", "replay-js"]) == 0
    javascript = capsys.readouterr().out
    assert (PROJECT / "site" / "replay.js").read_text() == javascript
    replay = json.loads(javascript.removeprefix("window.PATCHWORK_REPLAY = ").removesuffix(";\n"))
    assert replay["outcome"] == "Verified"
    assert replay["frames"][-1]["data"]["passed"]
    assert "source" in replay["frames"][-2]["data"]
    assert replay["frames"][0]["data"]["actual"] != replay["frames"][0]["data"]["expected"]


def test_demonstrations_default_to_training_partition(capsys):
    assert cli(["demonstrations", "--count", "12", "--leaves", "8"]) == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [record["spec"] for record in records] == list(
        specifications(count=12, leaves=8, split="train")
    )
    assert all(record["episode"]["trace"][-1]["info"]["success"] for record in records)


def test_interactive_trace_roundtrip(capsys, monkeypatch):
    assert cli(["demo", "--format", "json"]) == 0
    trace = json.loads(capsys.readouterr().out)
    commands = "\n".join(json_line(step["action"]) for step in trace["trace"])
    monkeypatch.setattr("sys.stdin", io.StringIO(commands + "\n"))
    assert cli(["agent"]) == 0
    transitions = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert transitions[0]["observation"] == trace["initial"]
    assert [r["observation"] for r in transitions[1:]] == [
        entry["observation"] for entry in trace["trace"]
    ]
    assert transitions[-1]["info"]["success"] is True


def test_protocol_bad_input_consumes_budget(capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("bad json\n"))
    assert cli(["agent", "--budget", "1"]) == 0
    transitions = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert transitions[-1]["truncated"]
    assert transitions[-1]["observation"]["event"] == "error"


def test_invalid_window_is_rejected_even_for_filtered_splits():
    with pytest.raises(ValueError):
        list(specifications(0, 0, split="test"))
