"""Verify the public-record adapter uses the released learned decisions on both tenants."""

from copy import deepcopy
from pathlib import Path

import pytest

from patchwork_lab import membership_policy, tenant_policy
from patchwork_lab.scale_study import digest
from patchwork_lab.tenant_env import TenantEnv
from patchwork_lab.transfer_study import CHECKPOINTS, frozen_inputs, run_repair

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def frozen():
    locator, models, _ = frozen_inputs(ROOT)
    return locator, models


def locate(locator, member):
    env = TenantEnv()
    opening, _ = env.reset(37104, member=member)
    search = membership_policy.locate(env, opening, locator)
    assert search["located"] and len(search["checks"]) <= 10
    return env, search["selection"]["observation"]


@pytest.mark.parametrize("agent", ("frozen", "fresh"))
def test_paired_scope_follows_the_inspected_consumer_and_frozen_weights(frozen, agent):
    locator, models = frozen
    model = models[agent]
    scopes, routes = set(), []
    for member in ("a", "b"):
        env, report = locate(locator, member)
        episode = tenant_policy.repair(env, report, model)
        assert episode["submitted"] and episode["success"]
        steps = episode["trace"]
        assert [s["action"]["type"] for s in steps] == ["inspect"] * 8 + ["submit"]
        actions = [s["action"]["component"] for s in steps[:-1]]
        source, consumer = (s["observation"]["data"] for s in steps[-3:-1])
        assert source["kind"] == "source" and consumer["kind"] == "consumer"
        assert (
            next(
                option["effective_rule"]
                for option in source["links"]
                if option["component"] == consumer["component"]
            )
            == source["component"]
        )
        terminal = steps[-1]["action"]
        assert terminal["citation"] == actions[-1] and terminal["evidence"] == actions
        assert terminal["edit"] == "tenant_only" and steps[-1]["reward"] == 1
        same = set(report["data"]["expected"]) == set(consumer["expected"])
        assert episode["policy_decisions"] == [
            *(["link", 1] for _ in range(7)),
            ["consumer", 1],
            ["owner:same" if same else "owner:different", 0 if same else 1],
        ]
        scopes.add(episode["scope"])
        routes.append(actions)

        # The same public records induce the opposite placement if the
        # learned ownership preferences are reversed, and native grading rejects it.
        reversed_model = deepcopy(model)
        for key in ("owner:same", "owner:different"):
            reversed_model["policy"][key].reverse()
        env, initial = locate(locator, member)
        with pytest.raises(ValueError, match="released"):
            tenant_policy.repair(env, initial, reversed_model)
        investigator = tenant_policy.TenantInvestigator(reversed_model["policy"], "trained")
        wrong = run_repair(env, initial, investigator)
        assert wrong["route"] == actions and wrong["scope"] != episode["scope"]
        assert not wrong["success"] and wrong["trace"][-1]["reward"] == -1
    assert scopes == {"shared", "local"} and routes[0] == routes[1]
    assert digest(model) == CHECKPOINTS[agent]


def test_order_of_record_ids_and_link_options_does_not_supply_the_answer(frozen):
    _, models = frozen
    for model in models.values():
        agent = tenant_policy.TenantInvestigator(model["policy"], "trained")
        report = {"expected": ["r2", "r1"]}
        consumer = {"component": "manifest-y", "expected": ["r1", "r2"]}
        assert agent.patch(report, None, consumer) == (
            "shared",
            {"edit": "tenant_only", "citation": "manifest-y"},
        )
        # Equal counts with different membership still require different ownership.
        assert agent.patch(report, None, {**consumer, "expected": ["r1", "r3"]})[0] == "local"
        links = [{"component": "d", "key": "k1"}, {"component": "e", "key": "k2"}]
        for options in (links, list(reversed(links))):
            record = {"kind": "manifest", "selector": "k2", "links": options}
            assert options[agent.select(record)]["component"] == "e"
