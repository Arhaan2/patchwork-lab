"""Regression coverage for the public-evidence solver and restricted policy grader."""

import json

import pytest

from patchwork_lab.scenarios import (
    FAMILIES,
    GENERATOR_VERSION,
    _evaluate,
    _parse,
    generate,
    reference_source,
)


def _first_policy(scenario):
    component = scenario.report()["component"]
    for _ in range(scenario.report()["depth"]):
        view = scenario.inspect(component)
        if view["source"] is not None:
            return component, view
        component = view["parent"]
    raise AssertionError("Report has no governing policy")


def test_seeded_public_view_is_deterministic_and_detached():
    a, b = generate(282), generate(282)
    assert a.report() == b.report()
    component, view = _first_policy(a)
    assert view == b.inspect(component)
    view["contract"]["parameter"] = -1
    assert a.inspect(component)["contract"]["parameter"] >= 2
    fixture = a.report()["fixture"]
    fixture.clear()
    assert a.report() == b.report()


def test_v1_fixture_replays_across_releases():
    scenario = generate(42)
    report = scenario.report()
    assert (report["version"], report["family"], report["component"]) == (
        "patchwork-1",
        "retention",
        "component-1031",
    )
    assert (report["fixture"], report["expected"], report["actual"]) == (
        {"requested_days": 0},
        0,
        89,
    )
    owner, view = _first_policy(scenario)
    assert (owner, view["contract"]["parameter"]) == ("unit-0b64", 89)


@pytest.mark.parametrize(
    "family,expression,cases",
    [
        (
            "retention",
            'min(sample["requested_days"], 7)',
            [({"requested_days": 6}, 6), ({"requested_days": 7}, 7), ({"requested_days": 8}, 7)],
        ),
        (
            "review-age",
            'sample["age_days"] <= 7',
            [({"age_days": 6}, True), ({"age_days": 7}, True), ({"age_days": 8}, False)],
        ),
        (
            "evidence-quorum",
            'sum(sample["attestations"]) >= 2',
            [
                ({"attestations": [False, True, False, False]}, False),
                ({"attestations": [True, False, True, False]}, True),
                ({"attestations": [False, True, True, True]}, True),
            ],
        ),
        (
            "label-redaction",
            '"[withheld]" if sample["classification"] >= 2 else sample["label"]',
            [
                ({"classification": 1, "label": "fixture-a"}, "fixture-a"),
                ({"classification": 2, "label": "fixture-b"}, "[withheld]"),
                ({"classification": 3, "label": "fixture-c"}, "[withheld]"),
            ],
        ),
    ],
)
def test_policy_semantics_against_independent_examples(family, expression, cases):
    policy = _parse(family, f"def apply_policy(sample):\n    return {expression}\n")
    for sample, expected in cases:
        actual = _evaluate(family, policy, sample)
        assert (type(actual), actual) == (type(expected), expected)


@pytest.mark.parametrize("depth,leaves", [(7, 2), (8, 1000), (7, 4096)])
def test_hierarchy_is_fully_traversable_and_reciprocal(depth, leaves):
    scenario = generate(3, depth=depth, leaves=leaves)
    node = scenario.report()["component"]
    while (parent := scenario.inspect(node)["parent"]) is not None:
        node = parent
    frontier = [node]
    seen = set()
    for i in range(depth):
        next_nodes = []
        for node in frontier:
            assert node not in seen
            seen.add(node)
            for child in scenario.inspect(node)["children"]:
                assert scenario.inspect(child)["parent"] == node
                next_nodes.append(child)
        if i == depth - 1:
            assert len(frontier) == leaves
            assert next_nodes == []
        frontier = next_nodes


def test_cross_seed_public_repairs_and_negative_controls():
    families = set()
    faults = set()
    for seed in range(80):
        scenario = generate(seed, depth=7 + seed % 2)
        report = scenario.report()
        families.add(report["family"])
        assert report["version"] == GENERATOR_VERSION
        assert json.loads(json.dumps(report)) == report
        leaf = report["component"]
        owner, view = _first_policy(scenario)
        faults.add(owner)
        policy = reference_source(report["family"], view["contract"]["parameter"])
        assert not scenario.check(leaf)["passed"]
        assert not scenario.grade(owner, view["source"])["passed"]
        assert scenario.check(leaf, (owner, policy))["passed"]
        result = scenario.grade(owner, policy)
        assert result["passed"] and result["checks"] > 1 and result["failures"] == 0
        assert scenario.check(leaf, (leaf, policy))["passed"]
        assert not scenario.grade(leaf, policy)["passed"]
        constant = f"def apply_policy(sample):\n    return {report['expected']!r}\n"
        assert scenario.check(leaf, (owner, constant))["passed"]
        assert scenario.grade(owner, constant)["failures"] > 0
    assert families == set(FAMILIES)
    assert len(faults) >= 60


def test_semantically_equivalent_source_is_accepted():
    scenario = next(s for i in range(150) if (s := generate(i)).report()["family"] == "review-age")
    owner, view = _first_policy(scenario)
    n = view["contract"]["parameter"]
    source = (
        "# Integer ages, including zero.\ndef apply_policy(sample):\n"
        f"    return sample['age_days'] < {n + 1}\n"
    )
    assert scenario.grade(owner, source)["passed"]


@pytest.mark.parametrize(
    "body",
    [
        "from os import environ",
        "def apply_policy(sample):\n    return len(sample)",
        "def apply_policy(sample=1):\n    return True",
        "def apply_policy(sample):\n    return sample.__class__",
        "@staticmethod\ndef apply_policy(sample):\n    return True",
        "x" * 2049,
        "def apply_policy(sample):\n    return parameter + 5",
    ],
)
def test_invalid_source_has_no_side_effects(body):
    s = generate(26)
    node, _ = _first_policy(s)
    expected = s.report()
    with pytest.raises(ValueError):
        s.grade(node, body)
    assert s.report() == expected


def test_reject_unknown_ids_and_invalid_configuration():
    s = generate(0)
    for key in (None, "not-a-key", "../shared", "workspace-FFFF", "0" * 1000):
        with pytest.raises(ValueError):
            s.inspect(key)
    for args in [(True,), (2**64,), (0, 4, 512), (0, 8, False), (0, 8, 5000)]:
        with pytest.raises(ValueError):
            generate(*args)
