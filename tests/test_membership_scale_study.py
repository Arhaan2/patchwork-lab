"""Check selection priority, genuine failures and the three-arm fresh-layout scorecard."""

import json
from collections import Counter
from pathlib import Path

import pytest

from patchwork_lab import membership_scale_study as study
from patchwork_lab.group_choice_env import GroupChoiceEnv

ROOT = Path(__file__).resolve().parents[1]


def cost_row(seed, costs, failure=None):
    return dict(
        seed=seed,
        failure=failure,
        locators={name: {"checks": n} for name, n in zip(study.pilot.LOCATORS, costs, strict=True)},
    )


def test_earliest_any_arm_difference_and_later_failure_take_precedence():
    issue = dict(phase="repair", locator="halving", agent="fresh", member="b")
    rows = [
        cost_row(14000, [10, 10, 10]),
        cost_row(14001, [10, 10, 9]),
        cost_row(14002, [9, 10, 10]),
        cost_row(14003, [10, 10, 10], issue),
    ]
    failure, difference = study.select(rows)
    assert failure == dict(seed=14003, **issue)
    assert difference == dict(seed=14001, counts=dict(guided=10, guarded=10, halving=9))
    assert study.select(rows[:1]) == (None, None)
    assert study.select([cost_row(14000, [10, 9, 10])])[1]["seed"] == 14000


@pytest.fixture(scope="module")
def policies():
    return study.repair_checkpoints(), study.group.fit_locator()


def test_missed_selection_is_replayed_and_tree_checked_separately(monkeypatch, policies):
    first, seed = study.TEST[:2]
    env = GroupChoiceEnv()
    initial, _ = env.reset(seed)
    locate = study.pilot.membership.locate
    located = locate(env, initial, policies[1])
    healthy = next(k for k in initial["data"]["exports"] if k != located["export"])

    def early_selection(env, opening, checkpoint):
        if opening != initial:
            return locate(env, opening, checkpoint)
        action = dict(type="select_export", component=healthy)
        selected = study.pilot.previous.transition(env, action)
        assert selected["observation"]["event"] == "miss"
        return dict(
            initial=opening,
            checks=[],
            selection=selected,
            located=False,
            export=healthy,
            remaining=opening["data"]["candidates"],
        )

    monkeypatch.setattr(study.pilot.membership, "locate", early_selection)
    scores, replay = study.compare(*policies, [first, seed])
    assert scores["first_difference"]["seed"] == first
    assert replay["seed"] == seed
    assert scores["first_failure"] == dict(
        seed=seed, phase="location", locator="guided", agent=None, member=None
    )
    assert replay["selection"] == "first_failure" and replay["slot"] is None
    assert (
        replay["locators"]["guided"]["export"] == healthy
        and not replay["locators"]["guided"]["located"]
    )
    assert scores["bound"]["guided"]["exports_verified"] == 2000
    assert scores["locators"]["guided"]["repairs"]["frozen"]["verified"] == 2
    assert not scores["repeatable_savings"]


def test_equal_costs_without_failures_produce_no_replay(policies):
    report = json.loads((ROOT / "benchmarks/membership-scale-v1.json").read_bytes())
    seed = next(
        row["seed"]
        for row in report["scores"]["cases"]
        if not row["failure"] and len(set(study.counts(row).values())) == 1
    )
    scores, replay = study.compare(*policies, [seed])
    assert scores["first_failure"] is scores["first_difference"] is replay is None


def test_counterfactual_failure_preserves_branch_evidence(monkeypatch, policies):
    seed = study.TEST.start
    env = GroupChoiceEnv()
    opening, _ = env.reset(seed)
    true_path = study.pilot.membership.locate(env, opening, policies[1])
    first = true_path["checks"][0]
    retained = set(first["retained"])
    other = [k for k in first["before"] if k not in retained]
    original = study.pilot.membership.chosen_half

    def invalid(order, candidates):
        return candidates[:1] if candidates == other else original(order, candidates)

    monkeypatch.setattr(study.pilot.membership, "chosen_half", invalid)
    scores, replay = study.compare(*policies, [seed])
    assert (
        scores["locators"]["guided"]["located"] == 1
        and scores["bound"]["guided"]["failed_layouts"] == 1
    )
    assert (
        scores["first_failure"]["phase"] == "bound" and replay["failure"] == scores["first_failure"]
    )
    assert replay["failure"]["witness"] == dict(
        previous_answers=[not first["observation"]["data"]["failed"]],
        candidates=other,
        checks_remaining=9,
    )
    assert not scores["repeatable_savings"]


def test_report_covers_full_window_and_declared_paired_savings_direction():
    report = json.loads((ROOT / "benchmarks/membership-scale-v1.json").read_bytes())
    previous = json.loads((ROOT / "benchmarks/membership-v1.json").read_bytes())
    assert report["agents"] == previous["agents"] and report["locator"] == previous["locator"]
    scores = report["scores"]
    cases = scores["cases"]
    assert [r["seed"] for r in cases] == list(study.TEST)
    assert (scores["first_failure"], scores["first_difference"]) == study.select(cases)
    for arm in study.pilot.LOCATORS:
        certified = 0
        failed = 0
        for row in cases:
            cert = row["bound"][arm]
            if "failure" in cert:
                failed += 1
            else:
                assert len(cert["export_depths_sha256"]) == 64
                assert sum(cert["depth_histogram"].values()) == cert["exports_verified"] == 1000
                assert cert["max_checks"] <= 10
                certified += 1000
        assert scores["bound"][arm]["exports_verified"] == certified
        assert scores["bound"][arm]["failed_layouts"] == failed
    for contender, baseline in study.COMPARISONS:
        deltas = Counter(
            r["locators"][baseline]["checks"] - r["locators"][contender]["checks"] for r in cases
        )
        paired = scores["paired"][f"{contender}_vs_{baseline}"]
        assert paired["delta_histogram"] == {str(k): v for k, v in deltas.items()}
        assert paired["total_saved"] == sum(k * v for k, v in deltas.items())
    for invalid in ([], [13000], [14000, 14000], [14001, 14000]):
        with pytest.raises(ValueError, match="ascending"):
            study.compare({}, {}, invalid)
