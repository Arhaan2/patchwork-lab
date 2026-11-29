"""The investigator learns the handler mapping, and keeps frozen evidence-driven decisions."""

import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import registry_learning as study
from patchwork_lab import revision_learning as paired


def handler_choice(model, mode, schema, low, high, order):
    agent = study.Investigator(model, mode)
    agent.select(
        {
            "kind": "configuration",
            "component": "cfg",
            "export_schema": schema,
            "selector": "b",
            "links": [{"key": "b", "component": "binding"}],
        }
    )
    links = [{"key": h, "component": "source-" + h} for h in order]
    index = agent.select(
        {"kind": "registry", "preferred_min": low, "preferred_max": high, "links": links}
    )
    return links[index]["key"]


def test_handler_choice_uses_remembered_schema_inclusive_bounds_and_learned_mapping():
    table = paired.empty(study.ROWS)
    table["handler:inside"] = [[4, 4], [4, -4]]
    table["handler:outside"] = [[4, -4], [4, 4]]
    for order in (study.HANDLERS, study.HANDLERS[::-1]):
        for schema in range(2, 7):
            result = handler_choice(table, "trained", schema, 3, 5, order)
            assert result == ("preferred" if 3 <= schema <= 5 else "fallback")
            for missing in ("masked_schema", "masked_range"):
                assert handler_choice(table, missing, schema, 3, 5, order) == "preferred"
    for key in ("handler:inside", "handler:outside"):
        table[key].reverse()
    assert handler_choice(table, "trained", 5, 3, 5, study.HANDLERS) == "fallback"
    assert handler_choice(table, "trained", 6, 3, 5, study.HANDLERS) == "preferred"


def test_registry_evaluation_is_frozen_and_scored_on_both_members():
    model = study.fit()
    original = deepcopy(model)
    result = study.evaluate(model, include_cases=True)
    for mask in ("masked_range", "masked_schema", "always_preferred"):
        control = result["policies"][mask]
        assert control["handler_correct"] == control["full_repairs"] == control["layouts"]
        assert control["paired_divergences"] == control["both_repaired"] == 0
    trained = result["summary"]
    assert trained["first_choice_correct"] == [trained["episodes"]] * 6
    assert trained["handler_correct"] == trained["full_repairs"] == 172
    assert trained["both_repaired"] == 86
    assert {g["handler_correct"] for g in trained["per_handler"].values()} == {86}
    assert all(g["episodes"] == g["full_repairs"] > 0 for g in trained["per_class"].values())
    recording = study.replay(model, 27)
    assert recording["divergence"]["observation"]["level"] == 5
    assert recording["divergence"]["action"]["level"] == 6
    for member in recording["members"]:
        decision = member["trace"][5]["decision"]
        assert (
            member["trace"][2]["observation"]["data"]["export_schema"] == decision["export_schema"]
        )
        assert decision["compatible"] == (member["handler"] == "preferred")
        assert decision["registry"] == member["route"][4]
        assert decision["configuration"] == member["route"][2]
    assert model == original
    with pytest.raises(ValueError):
        study.evaluate(paired.fit(layouts=100))


@pytest.mark.skipif(shutil.which("node") is None, reason="browser parity requires Node")
@pytest.mark.parametrize("episodes", [0, 16, 128])
def test_partial_registry_browser_sessions_match_live_environment(episodes):
    script = """
    global.window = global;
    require('./site/registry-data.js'); require('./site/registry-policy.js');
    const api = RegistryStudy, model = api.create();
    api.train(model, Number(process.argv[1]));
    const outputs = [api.checkpoint(model), api.replay(model), api.test(model)];
    process.stdout.write(JSON.stringify(outputs));
    """
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["node", "-e", script, str(episodes)], cwd=root, capture_output=True, check=True
    )
    checkpoint, recording, scores = json.loads(result.stdout)
    model = study.fit(episodes=episodes)
    assert checkpoint == model and recording == study.replay(model, 27)
    # JSON normalizes tuples in the Python layout signatures to arrays.
    assert scores == json.loads(json.dumps(study.evaluate(model)))
