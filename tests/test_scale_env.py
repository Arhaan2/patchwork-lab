"""The wider inventory is discoverable through the ordinary level-eight protocol."""

from collections import Counter
from itertools import product

import pytest

from patchwork_lab import consumer_learning as consumer
from patchwork_lab import revision_learning as paired
from patchwork_lab.consumer_env import LEVELS, MEMBERS
from patchwork_lab.scale_env import (
    ENDPOINTS,
    SCALE_VERSION,
    ScaleEnv,
    audit,
    layout_signature,
    split_for_seed,
)


def discover(seed, member):
    env = ScaleEnv(budget=5000)
    report = env.reset(seed, member)[0]["data"]
    pending = [link["component"] for link in report["links"]]
    records = {}
    while pending:
        key = pending.pop()
        assert key not in records
        obs, _, done, truncated, _ = env.step({"type": "inspect", "component": key})
        assert obs["event"] == "inspection" and not (done or truncated)
        row = records[key] = obs["data"]
        assert row["component"] == key
        pending.extend(link["component"] for link in row["links"])
    return report, records


def test_all_endpoints_are_reachable_and_pair_members_differ_only_at_one_contract():
    seed = 3002
    report, a = discover(seed, "a")
    other, b = discover(seed, "b")
    assert report == other and set(a) == set(b)
    assert report["version"] == SCALE_VERSION and report["consumer_endpoints"] == ENDPOINTS
    population = Counter(row["kind"] for row in a.values())
    assert tuple(population[k] for k in LEVELS) == layout_signature(seed)
    contracts = {row["consumer"] for row in a.values() if row["kind"] == "consumer"}
    assert len(contracts) == audit(seed)["endpoints"] == ENDPOINTS == 1000
    assert report["component"] not in contracts
    inheritor = audit(seed)["route"][-1]
    assert [key for key in a if a[key] != b[key]] == [inheritor]
    assert a[inheritor] == {**b[inheritor], "expected": a[inheritor]["expected"]}
    assert {a[inheritor]["expected"], b[inheritor]["expected"]} == {
        report["actual"],
        report["expected"],
    }
    for key, row in a.items():
        if row["kind"] != "source":
            continue
        assert sum(x["effective_rule"] == key for x in row["links"]) == 1
        for link in row["links"]:
            endpoint = a[link["component"]]
            assert (link["key"], link["effective_rule"]) == (
                endpoint["consumer"],
                endpoint["effective_rule"],
            )
            if endpoint["component"] == inheritor:
                continue
            # All unaffected endpoints already honor their contracts at baseline.
            before = (
                row["fallback_cap"] if link["effective_rule"] == key else endpoint["override_cap"]
            )
            assert before == endpoint["expected"]


def rollout(seed, member, mode, trace=False):
    policy = consumer.Investigator(paired.empty(consumer.ROWS), mode)
    return paired.rollout(ScaleEnv(), policy, seed, member, trace)


def test_reference_and_counterfactuals_use_the_native_action_surface():
    coverage = set()
    for seed in range(3000, 3009):
        info = audit(seed)
        assert min(info["fanouts"]) >= 2
        results = []
        for member in MEMBERS:
            result = rollout(seed, member, "reference", trace=True)
            assert result["success"] and result["route"] == info["route"]
            assert result["first_choice_correct"] == [True] * 8
            assert [len(t["decision"]["candidates"]) for t in result["trace"][:-1]] == info[
                "fanouts"
            ]
            assert result["trace"][-1]["observation"]["remaining"] == 1
            grade = result["trace"][-1]["observation"]["data"]
            assert grade["siblings_passed"] == grade["siblings"] == info["fanouts"][-1]
            assert grade["sibling_regressions"] == grade["failures"] == 0
            coverage.add((result["scope"], result["edit"]))
            env = ScaleEnv()
            for scope, edit in product(paired.SCOPES, paired.EDITS):
                env.reset(seed, member)
                for transition in result["trace"][:-1]:
                    env.step(transition["action"])
                candidates = result["trace"][3]["observation"]["data"]["candidates"]
                obs, _, done, _, _ = env.step(
                    {
                        "type": "submit",
                        "component": candidates[scope],
                        "edit": edit,
                        "evidence": result["route"],
                    }
                )
                repaired = (result["scope"], result["edit"]) == (scope, edit)
                assert done and obs["event"] == "submission" and obs["data"]["passed"] == repaired
                assert (obs["data"]["failures"] == 0) == repaired
            results.append(result)
        assert (
            results[0]["scope"] != results[1]["scope"] and results[0]["edit"] == results[1]["edit"]
        )
    assert coverage == set(product(paired.SCOPES, paired.EDITS))


def test_wrong_routes_terminate_with_a_grade_and_shared_state_stays_private():
    failed = rollout(3000, "a", "untrained", trace=True)
    assert not failed["success"] and not failed["route_correct"]
    assert not any(failed["first_choice_correct"])
    assert failed["trace"][-1]["observation"]["event"] == "submission"
    env = ScaleEnv()
    public = env.reset(3000, "a")[0]["data"]
    original = public["links"].copy()
    public["links"].clear()
    assert env.reset(3000, "b")[0]["data"]["links"] == original
    obs = env.step({"type": "inspect", "component": audit(3000)["route"][-1]})[0]
    assert obs["event"] == "error"
    assert rollout(3000, "a", "untrained") == {
        k: v for k, v in failed.items() if k not in ("trace", "initial")
    }


def test_population_shapes_are_reserved_and_pilot_covers_each_family():
    shapes = {split: set() for split in ("train", "validation", "test")}
    for seed in range(3000, 3120):
        shapes[split_for_seed(seed)].add(layout_signature(seed))
    assert [len(x) for x in shapes.values()] == [4, 3, 4]
    assert len(set.union(*shapes.values())) == 11
    for seed, split in (
        (0, "train"),
        (1999, "train"),
        (2000, "validation"),
        (2499, "validation"),
        (2500, "test"),
        (2999, "test"),
    ):
        assert split_for_seed(seed) == split and layout_signature(seed) in shapes[split]
    for bad_seed in (-1, True, 2**63):
        with pytest.raises(ValueError):
            ScaleEnv().reset(bad_seed)
