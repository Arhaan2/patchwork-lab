"""The learned policy must inspect the inheritor and choose the safe destination."""

from copy import deepcopy

from patchwork_lab import consumer_learning as study
from patchwork_lab import revision_learning as paired


def test_ranking_depends_on_observed_effective_rules_and_patch_depends_on_the_contract():
    table = paired.empty(study.ROWS)
    table["consumer"] = [[2, -2], [2, 2]]
    table["owner:same"] = [[2, 2], [2, -2]]
    table["owner:different"] = [[2, -2], [2, 2]]
    table["edit:max"] = [[2, -2], [2, 2]]
    rule = {"kind": "source", "component": "R", "operation": "max"}
    links = [{"effective_rule": "S"}, {"effective_rule": "R"}]
    for order in (links, links[::-1]):
        agent = study.Investigator(table, "trained")
        assert order[agent.select({**rule, "links": order})]["effective_rule"] == "R"
        for expected, scope in ((22, "shared"), (67, "local")):
            assert agent.patch({"expected": 22}, {}, {"expected": expected}) == (scope, "bound")
        masked = study.Investigator(table, "masked_relationship")
        assert masked.select({**rule, "links": order}) == 0
    table["consumer"].reverse()
    agent = study.Investigator(table, "trained")
    assert agent.select({**rule, "links": links}) == 0
    table["owner:different"].reverse()
    assert agent.patch({"expected": 22}, {}, {"expected": 67}) == ("shared", "bound")


def test_frozen_policy_routes_together_then_splits_the_safe_patch_on_unseen_layouts():
    model = study.fit()
    before = deepcopy(model)
    score = study.evaluate(model)
    trained = score["summary"]
    assert trained["consumer_correct"] == trained["owner_correct"] == trained["episodes"] == 172
    assert trained["consumers_checked"] == trained["consumers_passed"] == 344
    assert trained["sibling_regressions"] == 0
    assert trained["both_repaired"] == trained["paired_scope_divergences"] == 86
    assert trained["paired_divergences"] == 0
    for key in ("masked_contract", "always_local", "always_shared"):
        control = score["policies"][key]
        assert control["consumer_correct"] == 172
        assert control["owner_correct"] == control["full_repairs"] == 86
        assert control["both_repaired"] == control["paired_scope_divergences"] == 0
    blind = score["policies"]["masked_relationship"]
    assert blind["rule_correct"] == 172 and 0 < blind["consumer_correct"] < 172
    assert blind["consumer_correct"] == 2 * blind["both_repaired"]
    recorded = study.replay(model, 27)
    assert recorded["divergence"]["observation"]["key"] == "expected"
    assert recorded["divergence"]["observation"]["level"] == 8
    assert recorded["divergence"]["action"]["level"] == 9
    a, b = recorded["members"]
    assert a["route"] == b["route"] and a["edit"] == b["edit"] and a["scope"] != b["scope"]
    assert before == model
