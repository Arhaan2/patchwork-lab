"""Cross-check the executable telemetry modules, public record graph, and counterfactual grades."""

from itertools import product

import pytest

from patchwork_lab.telemetry_env import LEVELS, TelemetryEnv, _batch, reference_repair
from patchwork_lab.telemetry_stream.converters import converter, converter_source
from patchwork_lab.telemetry_stream.exporter import Stream, UnitContract


def open_incident(seed, member):
    env = TelemetryEnv()
    obs, _ = env.reset(seed, member)
    while len(obs["data"]["candidates"]) > 1:
        obs, _, done, truncated, _ = env.step({"type": "check_group", "group": "half"})
        assert obs["event"] == "group_check" and not done and not truncated
    (component,) = obs["data"]["candidates"]
    report, _, done, truncated, _ = env.step({"type": "select_export", "component": component})
    assert report["event"] == "report" and not done and not truncated
    return env, report


@pytest.mark.parametrize("seed", [19000, 19001, 19019])
def test_actual_batch_executes_exactly_one_broken_export(seed):
    batch = _batch(seed)
    opening, _ = TelemetryEnv().reset(seed)
    ids = opening["data"]["exports"]
    assert ids == [s.component for s in batch.exports] and len(set(ids)) == 1000
    failures = []
    for stream in batch.exports:
        units = stream.contract.public()
        factor = units["fine_per_coarse"]
        expected = (
            batch.request * factor
            if units["output_unit"] == stream.contract.fine
            else batch.request // factor
        )
        actual = stream.emit(batch.request)
        if expected != actual:
            failures.append((stream.component, expected, actual))
    assert failures == [
        (batch.target.component, opening["data"]["expected"], opening["data"]["actual"])
    ]
    assert batch.target.component not in str(
        {k: v for k, v in opening["data"].items() if k not in ("candidates", "exports", "cohorts")}
    )
    assert opening == TelemetryEnv().reset(seed, "b")[0]
    healthy = next(id_ for id_ in ids if id_ != batch.target.component)
    env = TelemetryEnv()
    env.reset(seed)
    obs, _, done, truncated, _ = env.step({"type": "select_export", "component": healthy})
    assert done and not truncated and obs["event"] == "miss"


def test_public_source_and_scoped_converter_behavior_agree():
    contract = UnitContract("millivolt", "volt", 1000, False)
    stream = Stream("meter", contract, "multiply")
    independent = Stream("dashboard", contract, "multiply", "divide")
    assert converter_source("divide", 1000) == (
        "SCALE = 1000\n\ndef convert(reading):\n    return reading // SCALE\n"
    )
    for v in (-1001, -1, 0, 1, 999, 1000, 1001):
        assert stream.emit(v) == v * 1000
        assert converter("divide", 1000)(v) == contract.expected(v) == v // 1000
        assert stream.emit(v, shared="divide") == stream.emit(v, override="divide") == v // 1000
        assert independent.emit(v, shared="multiply") == v // 1000
    for token in ("threshold", "bound", "1 + 1"):
        with pytest.raises(ValueError):
            converter_source(token, 1000)


def test_correct_scope_and_conversion_are_behaviorally_necessary_on_both_members():
    directions = set()
    for seed in range(19000, 19008):
        members = []
        for member in ("a", "b"):
            env, report = open_incident(seed, member)
            control = reference_repair(env, report)
            assert control["success"] and control["grade"]["failures"] == 0
            observations = [e["observation"]["data"] for e in control["trace"][:-1]]
            assert [r["kind"] for r in observations] == list(LEVELS)
            destinations = next(r["candidates"] for r in observations if "candidates" in r)
            assert observations[-2]["source"] == control["grade"]["source_before"]
            assert control["grade"]["source_after"] != control["grade"]["source_before"]
            route = control["route"]
            for scope, edit in product(("local", "shared"), ("multiply", "divide")):
                env, _ = open_incident(seed, member)
                for id_ in route:
                    env.step({"type": "inspect", "component": id_})
                action = {
                    "type": "submit",
                    "component": destinations[scope],
                    "edit": edit,
                    "evidence": route,
                }
                obs, _, done, truncated, _ = env.step(action)
                grade = obs["data"]
                correct = (scope, edit) == (control["scope"], control["edit"])
                assert done and not truncated and obs["event"] == "submission"
                assert grade["evidence_complete"]
                assert (grade["failures"] == 0) == grade["passed"] == correct
                if scope != control["scope"] and edit == control["edit"]:
                    assert grade["siblings_passed"] < grade["siblings"]
                    assert grade["sibling_regressions"] == (scope == "shared")
            members.append(control["scope"])
            directions.add(control["edit"])
        assert set(members) == {"shared", "local"}
    assert directions == {"multiply", "divide"}


def test_abstention_preserves_the_fault_and_invalid_citations_cannot_grade():
    env, report = open_incident(19001, "a")
    result, _, done, _, info = env.step({"type": "abstain", "evidence": []})
    grade = result["data"]
    assert result["event"] == "grade" and done and not info["success"]
    assert grade["source_before"] == grade["source_after"] and grade["sibling_regressions"] == 0
    assert grade["failures"] == grade["baseline_failures"] > 0
    assert grade["evidence_complete"] is False and grade["scope"] is grade["edit"] is None
    env, _ = open_incident(19001, "a")
    invalid, _, done, _, _ = env.step(
        {"type": "abstain", "evidence": [report["data"]["links"][0]["component"]]}
    )
    assert done and invalid["event"] == "error"


def test_isolated_display_exposes_the_contract_exercised_by_the_grader():
    for member in ("a", "b"):
        env, initial = open_incident(19000, member)
        record = initial["data"]
        while record["kind"] != "source":
            selected = next(link for link in record["links"] if link["key"] == record["selector"])
            record = env.step({"type": "inspect", "component": selected["component"]})[0]["data"]
        isolated = next(
            link for link in record["links"] if link["effective_rule"] != record["component"]
        )
        display = env.step({"type": "inspect", "component": isolated["component"]})[0]["data"]
        assert display["consumer"] == "isolated-display"
        assert display["expected"] == initial["data"]["expected"]
        assert display["effective_rule"] == isolated["effective_rule"]
