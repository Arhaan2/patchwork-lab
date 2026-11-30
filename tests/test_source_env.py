"""Exercise submitted source through public search, inspection, binding and grading."""

import pytest

from patchwork_lab.governing_env import GoverningEnv, reference_repair
from patchwork_lab.localization_study import transition
from patchwork_lab.source_env import SourcePatchEnv
from patchwork_lab.telemetry_stream.source_program import SourceProgram


def locate(env, seed, member):
    opening, _ = env.reset(seed, member)
    data = opening["data"]
    while len(data["candidates"]) > 1:
        data = env.step({"type": "check_group", "group": "half"})[0]["data"]
    (component,) = data["candidates"]
    return transition(env, {"type": "select_export", "component": component})["observation"]


@pytest.fixture(scope="module")
def pairs():
    cases = []
    for seed in (34000, 34001):
        for member in ("a", "b"):
            env = GoverningEnv()
            report = locate(env, seed, member)
            cases.append((seed, member, reference_repair(env, report)))
    return cases


def submit(case, action):
    seed, member, numeric = case
    env = SourcePatchEnv()
    locate(env, seed, member)
    for original in numeric["trace"][:-1]:
        assert transition(env, original["action"]) == original
    terminal = transition(env, action)
    assert terminal["terminated"] and not terminal["truncated"] and terminal["info"]["steps"] == 10
    return terminal


def module_action(numeric, source):
    action = {**numeric["trace"][-1]["action"], "edit": "source", "source": source}
    del action["factor"]
    return action


def test_numeric_parity_and_behaviorally_equivalent_composed_source(pairs):
    assert {r["scope"] for _, _, r in pairs} == {"local", "shared"}
    assert {r["factor"] for _, _, r in pairs} == {1000, 1024}
    for case in pairs:
        numeric = case[-1]
        last = numeric["trace"][-1]
        assert submit(case, last["action"]) == last
        # Dividing after adding one whole block, then subtracting one, also
        # preserves Python floor division on the negative test readings.
        code = (
            f"HALF = {numeric['factor'] // 2}\nBLOCK = HALF + HALF\n"
            "def convert(reading):\n    return (reading + BLOCK) // BLOCK - 1\n"
        )
        t = submit(case, module_action(numeric, code))
        g = t["observation"]["data"]
        assert t["reward"] == 1 and g["passed"] and g["edit_correct"]
        assert g["source_after"] == code
        assert g["source_before"] == numeric["grade"]["source_before"]
        assert g["source_valid"] and g["source_error"] is None and not g["execution_errors"]
        for key in (
            "boundary",
            "checked_inputs",
            "checks",
            "failures",
            "siblings_passed",
            "sibling_regressions",
            "scope",
            "behavioral_passed",
            "citation_correct",
        ):
            assert g[key] == numeric["grade"][key]


def test_source_grade_executes_every_affected_call_and_preserves_isolated_display(pairs):
    case = next(case for case in pairs if case[-1]["scope"] == "local")
    numeric = case[-1]
    code = f"def convert(reading):\n    return reading // {numeric['factor']}\n"
    action = module_action(numeric, code)
    shared = numeric["trace"][5]["observation"]["data"]["candidates"]["shared"]
    grade = submit(case, {**action, "component": shared})["observation"]["data"]
    assert grade["target_failures"] == 0 and grade["edit_correct"]
    assert not grade["passed"] and grade["citation_correct"] and not grade["scope_correct"]
    assert grade["siblings_passed"] == grade["sibling_regressions"] == 1

    # This converter coincides with the report, then fails the hidden boundary.
    constant = submit(case, {**action, "source": "def convert(reading):\n    return 2\n"})
    g = constant["observation"]["data"]
    assert not g["passed"] and g["checks"] == 36 and g["failures"] > 0
    assert g["boundary"]["actual"] == 2 and not g["execution_errors"]
    assert not g["sibling_regressions"] and not g["edit_correct"]


@pytest.mark.parametrize(
    ("code", "valid", "errors"),
    [
        ("def convert(reading)", False, 12),
        ("def convert(reading): return reading\x00", False, 12),
        (chr(0xD800), False, 12),
        ("def convert(reading):\n    return abs(reading)", False, 12),
        ("def convert(reading):\n    return reading // reading", True, 1),
        ("def convert(reading):\n    return reading * 4611686018427387904", True, None),
    ],
)
def test_bad_source_produces_native_failed_grade_and_replay(pairs, code, valid, errors):
    case = next(case for case in pairs if case[-1]["scope"] == "local")
    action = module_action(case[-1], code)
    t = submit(case, action)
    g = t["observation"]["data"]
    assert not g["passed"] and t["reward"] == -1 and g["citation_correct"]
    assert g["source_valid"] is valid and g["source_error"]
    assert g["source_after"] == code and g["checks"] == 36
    if errors is None:
        assert g["execution_errors"] > 0
    else:
        assert g["execution_errors"] == errors
    assert submit(case, action) == t


def test_source_still_needs_inspected_evidence_and_only_one_edit_format(pairs):
    case = pairs[0]
    numeric = case[-1]
    action = module_action(numeric, numeric["grade"]["source_after"])
    for missing in ("citation", "evidence"):
        candidate = dict(action)
        if missing == "evidence":
            candidate["evidence"] = candidate["evidence"][1:]
        else:
            del candidate[missing]
        grade = submit(case, candidate)["observation"]["data"]
        assert grade["behavioral_passed"] and not grade["passed"]
    t = submit(case, {**action, "citation": "unseen-contract"})
    assert t["observation"]["event"] == "error" and t["reward"] == -1
    t = submit(case, {**action, "factor": 1000})
    assert t["observation"]["event"] == "error" and t["reward"] == -1


@pytest.mark.parametrize(
    "source",
    [
        "import math\ndef convert(reading): return 1",
        "def convert(reading, x=1): return x",
        "def convert(reading): return True",
        "def convert(reading): return reading * 2 ** 90",
        "def convert(reading): return foreign",
        "def convert(reading): return 1" + " " * 2048,
    ],
)
def test_converter_grammar_rejects_unsupported_modules(source):
    assert SourceProgram.parse(source).error
