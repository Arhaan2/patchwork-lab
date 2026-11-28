"""Frozen paired evaluation, observable decisions and Python/browser parity."""

import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab.learning import PolicyRng
from patchwork_lab.revision_env import MEMBERS, layout_signature
from patchwork_lab.revision_learning import (
    Investigator,
    cases,
    empty,
    evaluate,
    fit,
    replay,
    run,
    summarize,
    validate,
)


def test_held_out_structures_and_pairs():
    splits = ("train", "validation", "test")
    seeds = {s: {seed for seed, _ in cases(1000, s)} for s in splits}
    assert sum(map(len, seeds.values())) == len(set.union(*seeds.values())) == 1000
    for split, counts in zip(splits, ({0, 1}, {2}, {3}), strict=True):
        assert set(cases(1000, split)) == {(seed, m) for seed in seeds[split] for m in MEMBERS}
        assert {layout_signature(seed).count(3) for seed in seeds[split]} == counts


def test_ranker_uses_displayed_selector_and_can_learn_either_preference():
    table = empty()
    table["link"] = [[1, -1], [1, 1]]
    links = [
        {"key": "a", "component": "x"},
        {"key": "b", "component": "y"},
        {"key": "c", "component": "z"},
    ]
    for permuted in (links, links[::-1]):
        for candidate in permuted:
            record = {"kind": "manifest", "links": permuted, "selector": candidate["key"]}
            assert permuted[Investigator(table, "trained").select(record)] == candidate
            assert Investigator(table, "masked_manifest").select(record) == 0
    table["link"].reverse()
    record = {"kind": "revision", "links": links, "selector": "a"}
    assert Investigator(table, "trained").select(record) == 1


def test_reward_learning_frozen_pair_and_evidence_controls():
    model = fit(layouts=100)
    original = deepcopy(model)
    result = evaluate(model, include_cases=True)
    scores = result["policies"]
    trained = scores["trained"]
    assert trained["both_repaired"] == trained["layouts"] > 0
    assert all(
        group["full_repairs"] == group["episodes"] > 0 for group in trained["per_class"].values()
    )
    for mode in ("masked_manifest", "wrong_route", "untrained"):
        assert scores[mode]["both_repaired"] == 0
    assert scores["masked_manifest"]["route_correct"] == trained["layouts"]
    assert scores["masked_manifest"]["paired_divergences"] == 0
    assert scores["wrong_route"]["first_choice_correct"] == [trained["episodes"], 0, 0, 0, 0]
    pair = replay(model, 27)
    for member in pair["members"]:
        assert member["scope"] in ("local", "shared")
        assert member["edit"] in ("bound", "threshold")
        previous = member["initial"]
        for transition in member["trace"][:-1]:
            choices = previous["data"]["links"]
            assert transition["decision"]["candidates"] == choices
            assert transition["action"]["component"] in {c["component"] for c in choices}
            previous = transition["observation"]
    assert pair["divergence"]["action"]["level"] == 2
    assert pair["divergence"]["observation"]["field"] == "active_revision"
    assert model == original
    with pytest.raises(ValueError, match="training layout"):
        run(27, "a", model["policy"], rng=PolicyRng(17))
    with pytest.raises(ValueError, match="both revisions"):
        summarize(result["cases"]["trained"][:1])


def test_invalid_checkpoints_are_rejected():
    model = fit(layouts=100, episodes=1)
    for bad in (None, False, 4, [], {"format": "wrong"}, {**model, "policy": None}):
        with pytest.raises(ValueError):
            validate(bad)
    broken = deepcopy(model)
    broken["policy"]["link"][0][0] += 1
    with pytest.raises(ValueError):
        evaluate(broken)


@pytest.mark.skipif(shutil.which("node") is None, reason="browser parity requires Node")
@pytest.mark.parametrize("episodes", [0, 16, 128])
def test_partial_browser_checkpoint_replays_live_python(episodes):
    root = Path(__file__).resolve().parents[1]
    script = """
    global.window = global;
    require('./site/revision-data.js'); require('./site/revision-policy.js');
    const api = RevisionStudy, model = api.create();
    api.train(model, Number(process.argv[1]));
    const result = [api.checkpoint(model), api.replay(model), api.test(model).policies];
    process.stdout.write(JSON.stringify(result));
    """
    result = subprocess.run(
        ["node", "-e", script, str(episodes)], cwd=root, capture_output=True, check=True
    )
    checkpoint, pair, scores = json.loads(result.stdout)
    model = fit(episodes=episodes)
    assert model == checkpoint
    assert replay(model, 27) == pair
    assert evaluate(model)["policies"] == scores
