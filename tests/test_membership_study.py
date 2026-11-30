"""Check exhaustive coverage, matched outcomes and the first winning episode."""

import json
from collections import Counter
from pathlib import Path

import pytest

from patchwork_lab import membership_study as study
from patchwork_lab.group_choice_env import GroupChoiceEnv

ROOT = Path(__file__).resolve().parents[1]


def test_exhaustive_verifier_rejects_an_oversized_branch_outside_the_actual_trace(monkeypatch):
    env = GroupChoiceEnv()
    opening, _ = env.reset(study.TEST.start)
    checkpoint = study.group.fit_locator()
    run = study.membership.locate(env, opening, checkpoint)
    first = run["checks"][0]
    retained = set(first["retained"])
    other = [x for x in first["before"] if x not in retained]
    choose = study.membership.chosen_half

    def broken(order, candidates):
        return candidates[:1] if candidates == other else choose(order, candidates)

    monkeypatch.setattr(study.membership, "chosen_half", broken)
    with pytest.raises(ValueError, match="submit a half"):
        study.verify_tree("guided", opening, checkpoint, run)


def test_published_bounds_and_scores_cover_every_export_and_layout():
    report = json.loads((ROOT / "benchmarks/membership-v1.json").read_bytes())
    pilot = json.loads((ROOT / "benchmarks/budget-v1.json").read_bytes())
    assert report["agents"] == pilot["agents"] and report["locator"] == pilot["locator"]
    scores = report["scores"]
    cases = scores["cases"]
    assert [c["seed"] for c in cases] == list(study.TEST)
    for name in study.LOCATORS:
        histogram = Counter()
        for case in cases:
            cert = case["bound"][name]
            assert len(cert["export_depths_sha256"]) == 64
            assert sum(cert["depth_histogram"].values()) == cert["exports_verified"] == 1000
            assert 1 <= cert["min_checks"] <= cert["max_checks"] <= 10
            histogram.update(cert["depth_histogram"])
        assert scores["bound"][name]["depth_histogram"] == histogram
        assert scores["bound"][name]["exports_verified"] == sum(histogram.values()) == 64000
    for a, b in study.COMPARISONS:
        pairs = scores["paired"][f"{a}_vs_{b}"]
        counts = Counter(c["locators"][b]["checks"] - c["locators"][a]["checks"] for c in cases)
        assert counts == {int(k): v for k, v in pairs["delta_histogram"].items()}
        assert sum(k * v for k, v in counts.items()) == pairs["total_saved"]
        assert pairs["contender_checks"] == scores["locators"][a]["checks"]
        assert pairs["baseline_checks"] == scores["locators"][b]["checks"]
    for seeds in ([], [12999], [13000, 13000]):
        with pytest.raises(ValueError, match="fresh membership pilot"):
            study.compare({}, {}, seeds)


def test_no_replay_when_search_costs_tie(monkeypatch):
    scores = json.loads((ROOT / "benchmarks/membership-v1.json").read_bytes())["scores"]
    tied = next(row for row in scores["cases"] if row["savings_vs_guarded"] == 0)
    monkeypatch.setattr(study, "evaluate_pair", lambda seed, models, checkpoint: (tied, {}, {}))
    subset, replay = study.compare({}, {}, [tied["seed"]])
    assert replay is None and subset["first_win"] is None


def test_first_win_reproduces_all_three_searches_and_twelve_member_repairs():
    encoded = (ROOT / "site/membership-data.js").read_text()
    browser = json.loads(
        encoded.removeprefix("globalThis.PATCHWORK_MEMBERSHIP = ").removesuffix(";\n")
    )
    scores = json.loads((ROOT / "benchmarks/membership-v1.json").read_bytes())["scores"]
    first = next(
        (
            row
            for row in scores["cases"]
            if row["locators"]["guided"]["checks"] < row["locators"]["guarded"]["checks"]
            and all(
                loc["located"]
                and all(r["pairs"] and not r["regressions"] for r in loc["repairs"].values())
                for loc in row["locators"].values()
            )
        ),
        None,
    )
    replay = browser["replay"]
    if first is None:
        assert replay is None and scores["first_win"] is None
        return
    assert replay["seed"] == scores["first_win"]["seed"] == first["seed"]
    assert replay["checks_saved"] == first["savings_vs_guarded"]
    slot = replay["slot"]
    assert slot["guided_depth"] == len(replay["locators"]["guided"]["checks"])
    assert slot["short_slots"] == len(slot["short_slot_exports"]) == 24
    for name, path in replay["locators"].items():
        assert [c["group"] for c in path["checks"]] == first["locators"][name]["groups"]
        for pair in path["agents"].values():
            for member in pair["members"]:
                env = GroupChoiceEnv()
                view, _ = env.reset(replay["seed"], member["member"])
                manifest = view["data"]["exports"]
                assert manifest[slot["manifest_position"] - 1] == path["export"]
                for step in path["checks"]:
                    action = {"type": "check_group", "group": step["group"]}
                    if step["group"] == "assigned_half":
                        action["exports"] = step["tested_exports"]
                    assert step["before_count"] == len(view["data"]["candidates"])
                    view = env.step(action)[0]
                    assert view["event"] == "group_check"
                    assert view["data"]["failed"] == step["failed"]
                    assert view["data"]["candidates"] == step["retained_exports"]
                assert view["data"]["candidates"] == [path["export"]]
                submit = env.step({"type": "select_export", "component": path["export"]})[0]
                assert submit == member["initial"]
                for step in member["trace"]:
                    actual = study.previous.transition(env, step["action"])
                    assert all(step[k] == v for k, v in actual.items())
                assert actual["info"]["success"] and member["success"]
