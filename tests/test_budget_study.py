"""Check the paired populations, the historic control and the actual rejected-check recording."""

import json
from pathlib import Path

import pytest

from patchwork_lab import budget_study as study
from patchwork_lab import group_choice_study as original
from patchwork_lab.group_choice_env import GroupChoiceEnv

ROOT = Path(__file__).resolve().parents[1]


def test_regression_comparison_uses_the_previously_published_control_and_policies():
    prior = json.loads((ROOT / "benchmarks/group-choice-v1.json").read_text())
    current = json.loads((ROOT / "benchmarks/budget-v1.json").read_text())
    assert current["agents"] == prior["agents"] and current["locator"] == prior["locator"]
    rerun = current["scores"]["original"]
    for old, new in zip(prior["scores"]["cases"], rerun["cases"], strict=True):
        assert old["seed"] == new["seed"]
        assert new["locators"]["halving"] == old["locators"]["halving"]
        assert new["unguarded"] == {k: old["locators"]["trained"][k] for k in ("checks", "located")}
    assert rerun["unguarded"]["recovered_seeds"] == rerun["unguarded"]["missed_seeds"]
    assert len(rerun["unguarded"]["missed_seeds"]) == 4


def test_window_boundaries_and_search_and_repair_denominators():
    assert set(study.FRESH).isdisjoint(set(study.ORIGINAL) | set(original.TRAIN))
    report = json.loads((ROOT / "benchmarks/budget-v1.json").read_text())
    for split, window in study.WINDOWS.items():
        scores = report["scores"][split]
        assert [row["seed"] for row in scores["cases"]] == list(window)
        totals = scores["locators"]
        assert scores["checks_saved"] == totals["halving"]["checks"] - totals["guarded"]["checks"]
        for name, summary in scores["locators"].items():
            rows = [c["locators"][name] for c in scores["cases"]]
            assert summary["checks"] == sum(r["checks"] for r in rows)
            assert all(
                1 <= r["checks"] == len(r["groups"]) <= 10 and r["remaining"] == 1 for r in rows
            )
            for agent, metrics in summary["repairs"].items():
                assert metrics["episodes"] == 2 * len(window)
                for key, value in metrics.items():
                    assert value == sum(r["repairs"][agent][key] for r in rows)
        for invalid in ([], [window.start] * 2, [7000], [window.start + 1, window.start]):
            with pytest.raises(ValueError, match="evaluation split"):
                study.compare({}, {}, split, seeds=invalid)


def test_first_rejection_recording_replays_the_chosen_checks_and_single_export():
    report = json.loads((ROOT / "benchmarks/budget-v1.json").read_text())
    encoded = (ROOT / "site/budget-data.js").read_text()
    browser = json.loads(encoded.removeprefix("globalThis.PATCHWORK_BUDGET = ").removesuffix(";\n"))
    replay = browser["replay"]
    first = next(
        (split, case["seed"], i)
        for split in study.WINDOWS
        for case in report["scores"][split]["cases"]
        for i in case["locators"]["guarded"]["rejected_checks"]
    )
    assert (replay["split"], replay["seed"], replay["check"]) == first
    control = GroupChoiceEnv()
    opening, _ = control.reset(replay["seed"])
    unguarded = original.locate(control, opening, original.fit_locator(), "trained")
    i = replay["check"] - 1
    assert [s["action"]["group"] for s in unguarded["checks"][:i]] == [
        s["group"] for s in replay["checks"][:i]
    ]
    assert unguarded["checks"][i]["action"]["group"] == replay["proposed"]["group"]
    env = GroupChoiceEnv()
    view, _ = env.reset(replay["seed"])
    for n, step in enumerate(replay["checks"], 1):
        options = {item["group"]: item for item in view["data"]["options"]}
        size = len(view["data"]["candidates"])
        assert step["check"] == n
        assert options[step["group"]]["count"] == step["tested_count"]
        assert size - step["tested_count"] == step["complement_count"]
        if n == replay["check"]:
            assert replay["clue"] == view["data"]["clue"] and replay["before_count"] == size
            capacity = 2 ** (view["remaining"] - 1)
            assert (capacity, view["remaining"] - 1) == (
                replay["capacity"],
                replay["checks_left_after"],
            )
            proposed, chosen = replay["proposed"], replay["chosen"]
            assert proposed["group"] != chosen["group"] == step["group"]
            for fork in (proposed, chosen):
                assert options[fork["group"]]["count"] == fork["tested_count"]
                assert fork["tested_count"] + fork["complement_count"] == size
            assert max(proposed["tested_count"], proposed["complement_count"]) > capacity
            assert max(chosen["tested_count"], chosen["complement_count"]) <= capacity
        view, *_ = env.step({"type": "check_group", "group": step["group"]})
        assert view["event"] == "group_check" and step["failed"] == view["data"]["failed"]
        assert step["retained_count"] == len(view["data"]["candidates"])
    assert view["data"]["candidates"] == [replay["export"]]
    view, *_ = env.step({"type": "select_export", "component": replay["export"]})
    assert view["event"] == "report" and replay["located"]
