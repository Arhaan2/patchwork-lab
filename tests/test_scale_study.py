"""Release identity, held-out isolation, and replay selection at scale."""

from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import consumer_learning as consumer
from patchwork_lab import revision_learning as paired
from patchwork_lab import scale_study as scale
from patchwork_lab.learning import PolicyRng


def test_frozen_checkpoint_matches_original_published_bytes():
    baseline = Path(__file__).resolve().parents[1] / "site" / "consumer-data.js"
    assert f'"checkpoint_sha256":"{scale.RELEASE_DIGEST}"' in baseline.read_text()
    assert scale.digest(scale.released_checkpoint()) == scale.RELEASE_DIGEST


def test_no_test_validation_or_pilot_updates():
    table = paired.empty(consumer.ROWS)
    before = deepcopy(table)
    for seed in (2000, 2500, 3000):
        with pytest.raises(ValueError, match="training layout"):
            scale.run_episode(seed, "a", table, rng=PolicyRng(17))
    assert table == before


def test_first_failed_pair_retraces_both_policies_without_updating_them(monkeypatch):
    monkeypatch.setitem(scale.SPLITS, "test", range(2500, 2503))
    table = paired.empty(consumer.ROWS)
    models = {name: {"policy": deepcopy(table)} for name in scale.AGENTS}
    before = deepcopy(models)
    scores = scale.compare(models, "test")
    first = scores["first_failure"]
    assert first["agent"] == "frozen"
    bits = scores["episode_pass_bits"]["frozen"]
    index = bits.index("0")
    assert (first["seed"], first["member"]) == (2500 + index // 2, scale.MEMBERS[index % 2])
    assert scores["head_to_head"]["neither"] == 3
    for summary in scores["policies"].values():
        assert sum(summary["first_mistakes"].values()) == 6 - summary["full_repairs"]
        assert sum(
            bucket["first_mistakes"]
            for stage in summary["by_stage_fanout"].values()
            for bucket in stage.values()
        ) == sum(summary["first_mistakes"][key] for key in scale.LEVELS)
    example = scale.replay(models, {"first_failure": None}, scores)
    assert example["selection"] == "first_failure" and example["first_failure"] == first
    for name in scale.AGENTS:
        members = example["agents"][name]["members"]
        assert [m["member"] for m in members] == list(scale.MEMBERS)
        assert not members[index % 2]["success"]
    assert before == models


def test_complete_success_replays_first_test_pair(monkeypatch):
    monkeypatch.setitem(scale.SPLITS, "test", range(2500, 2502))
    # A deterministic reference table makes the success-archive path testable even if
    # a future learned checkpoint genuinely fails. The published run uses actual training.
    table = paired.empty(consumer.ROWS)
    for key, choice in {
        "link": 1,
        "consumer": 1,
        "owner:same": 0,
        "owner:different": 1,
        "edit:min": 0,
        "edit:max": 1,
        "handler:inside": 0,
        "handler:outside": 1,
        "rule:present": 1,
        "rule:absent": 0,
    }.items():
        table[key][choice] = [1, 1]
    models = {name: {"policy": table} for name in scale.AGENTS}
    scores = scale.compare(models, "test")
    example = scale.replay(models, {"first_failure": None}, scores)
    assert scores["head_to_head"] == {"both": 2, "frozen_only": 0, "fresh_only": 0, "neither": 0}
    assert example["seed"] == 2500 and example["first_failure"] is None
    assert example["selection"] == "first_success"
    for replay in example["agents"].values():
        assert replay["divergence"]["observation"]["level"] == 8
        assert replay["divergence"]["action"]["level"] == 9
