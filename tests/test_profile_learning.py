"""Train, freeze and replay the profile lookup against held-out synthetic retention faults."""

import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import consumer_learning
from patchwork_lab import profile_learning as study
from patchwork_lab import revision_learning as paired
from patchwork_lab.profile_study import coverage


def policy_choice(table, profile, mode, fields, keys):
    agent = study.Investigator(table, mode)
    agent.select(
        {
            "kind": "manifest",
            "component": "manifest",
            "export_profile": profile,
            "selector": "v2",
            "links": [{"key": "v2", "component": "revision"}],
        }
    )
    links = [{"key": key, "component": str(i)} for i, key in enumerate(keys)]
    index = agent.select({"kind": "handler", "profile_fields": fields, "links": links})
    return links[index]["key"]


def test_rule_choice_joins_the_remembered_profile_and_field_and_learns_the_role():
    table = paired.empty(study.ROWS)
    table["rule:present"] = [[4, -4], [4, 4]]
    table["rule:absent"] = [[4, 4], [4, -4]]
    fields = [
        {"profile": "archive", "field": "compression"},
        {"profile": "preview", "field": "retention"},
    ]
    keys = ["default", "archive", "preview"]
    for order in (keys, keys[::-1]):
        assert policy_choice(table, "preview", "trained", fields, order) == "preview"
        assert policy_choice(table, "archive", "trained", fields, order) == "default"
        for mode in ("masked_profile", "masked_fields", "always_default"):
            assert policy_choice(table, "preview", mode, fields, order) == "default"
    table["rule:present"].reverse()
    assert policy_choice(table, "preview", "trained", fields, keys) == "default"
    # If a modified unknown row chooses a profile, masked memory cannot select its real name.
    table["rule:unknown"] = [[4, -4], [4, 4]]
    assert policy_choice(table, "preview", "masked_profile", fields, keys) == "archive"
    assert policy_choice(table, "preview", "masked_fields", fields, keys) == "preview"


def test_frozen_score_separates_the_rule_decision_from_an_earlier_handler_choice():
    model = study.fit()
    original = deepcopy(model)
    score = study.evaluate(model)
    trained = score["summary"]
    assert trained["first_choice_correct"] == [172] * 7
    assert trained["both_repaired"] == 86
    assert trained["rule_correct"] == trained["handler_correct"] == trained["full_repairs"] == 172
    for mask in ("masked_profile", "masked_fields", "always_default"):
        control = score["policies"][mask]
        assert control["handler_correct"] == 172
        assert control["rule_correct"] == control["full_repairs"] == 86
        assert control["both_repaired"] == control["paired_divergences"] == 0
    featured = study.replay(model, 27)
    assert featured["divergence"]["observation"]["level"] == 6
    assert featured["divergence"]["observation"]["key"] == "profile_fields"
    assert featured["divergence"]["action"]["level"] == 7
    assert {m["rule"] for m in featured["members"]} == {"default", "profile"}
    for m in featured["members"]:
        lookup = m["trace"][6]["decision"]
        assert lookup["manifest"] == m["route"][0]
        assert lookup["export_profile"] == m["trace"][0]["observation"]["data"]["export_profile"]
        assert lookup["handler_record"] == m["route"][5]
        assert lookup["matched"] == (m["rule"] == "profile")
    assert model == original


def test_held_out_tables_recur_with_different_profiles_and_handlers_cross_all_repairs():
    covered = coverage()
    assert covered["tables_reused_with_different_profiles_and_opposite_rules"] > 0
    for rules in covered["repair_classes_by_handler_and_rule"].values():
        assert set(rules) == {"profile", "default"}
        for classes in rules.values():
            assert set(classes) == {
                "shared-bound",
                "shared-threshold",
                "local-bound",
                "local-threshold",
            }
            assert all(classes.values())


@pytest.mark.skipif(shutil.which("node") is None, reason="browser parity requires Node")
@pytest.mark.parametrize("episodes", [0, 16, 128, 1602])
@pytest.mark.parametrize(
    ("name", "implementation"), [("profile", study), ("consumer", consumer_learning)]
)
def test_browser_checkpoint_held_out_scores_and_recording_match_real_environment(
    episodes, name, implementation
):
    script = """
    global.window = global;
    const name = process.argv[2];
    require('./site/'+name+'-data.js'); require('./site/'+name+'-policy.js');
    const api = name === 'consumer' ? ConsumerStudy : ProfileStudy, model = api.create();
    api.train(model, Number(process.argv[1]));
    const results = [api.checkpoint(model), api.test(model), api.replay(model)];
    process.stdout.write(JSON.stringify(results));
    """
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["node", "-e", script, str(episodes), name],
        cwd=root,
        capture_output=True,
        check=True,
    )
    checkpoint, scores, recording = json.loads(result.stdout)
    model = implementation.fit(episodes=episodes)
    assert checkpoint == model
    assert scores == json.loads(json.dumps(implementation.evaluate(model)))
    assert recording == implementation.replay(model, 27)
