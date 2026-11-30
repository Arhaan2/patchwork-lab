"""Exercise the frozen evaluation, including a failure on one member of a pair."""

from pathlib import Path
from unittest.mock import patch

import pytest

from patchwork_lab import factor_study, governing_learning, governing_study
from patchwork_lab import governing_scale_study as study
from patchwork_lab.governing_env import GoverningEnv, reference_repair
from patchwork_lab.localization_study import handoff, transition
from patchwork_lab.scale_study import digest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def frozen_inputs():
    return study.released(ROOT)


def test_frozen_pairs_share_one_search_and_respect_both_budgets(frozen_inputs):
    assert study.TEST == range(27000, 30000)
    assert set(study.TEST).isdisjoint(governing_study.TEST)
    assert set(study.TEST).isdisjoint(governing_learning.TRAIN)
    before = digest(frozen_inputs)
    seeds = [study.TEST.start, study.TEST.stop - 1]
    scores, cases, replay = study.compare(*frozen_inputs, seeds=seeds)
    assert digest(frozen_inputs) == before
    assert scores["first_failure"] is replay is None
    assert [case["seed"] for case in cases] == seeds
    assert scores["layouts"] == scores["locator"]["located"] == len(seeds)
    assert scores["locator"]["checks"] == sum(case["checks"] for case in cases)
    assert scores["locator"]["max_checks"] == max(case["checks"] for case in cases) <= 10
    for case in cases:
        assert case["located"] and 1 <= case["checks"] <= 10
        for member in ("a", "b"):
            rows = [case["agents"][name][member] for name in ("frozen", "fresh")]
            assert rows[0]["expected_contract"] == rows[1]["expected_contract"]
            for row in rows:
                assert row["citation"] == row["expected_contract"]
                assert row["cited"] and row["behavioral_passed"] and row["success"]
                assert row["actions"] == 10
                assert row["consumer_regressions"] == 0
        for members in case["agents"].values():
            assert members["a"]["expected_contract"] != members["b"]["expected_contract"]
    for agent in scores["agents"].values():
        assert agent["verified"] == agent["cited"] == agent["episodes"] == 2 * len(seeds)
        assert agent["pairs"] == len(seeds)
        assert agent["max_repair_actions"] == 10
        assert agent["consumer_regressions"] == 0


def active_schema(seed, member, locator):
    search = factor_study.locate(seed, GoverningEnv, locator)
    env, report = handoff(seed, member, search, env_type=GoverningEnv)
    reference = reference_repair(env, report)
    consumer = next(
        step["observation"]["data"]
        for step in reference["trace"]
        if step["observation"]["data"].get("kind") == "consumer"
    )
    return consumer["active_schema"], reference["scope"]


def test_locator_miss_records_its_terminal_action_and_skips_repair(frozen_inputs, monkeypatch):
    locator, _, _ = frozen_inputs
    seed = study.TEST.start
    located = factor_study.locate(seed, GoverningEnv, locator)
    healthy = next(x for x in located["initial"]["data"]["exports"] if x != located["export"])

    def choose_healthy(env, opening, _checkpoint):
        selected = transition(env, {"type": "select_export", "component": healthy})
        return dict(
            initial=opening,
            checks=[],
            selection=selected,
            located=False,
            export=healthy,
            remaining=opening["data"]["candidates"],
        )

    monkeypatch.setattr(study.membership_policy, "locate", choose_healthy)
    scores, _, replay = study.compare(*frozen_inputs, seeds=[seed])
    assert scores["locator"]["located"] == 0
    assert scores["first_failure"]["phase"] == "localization"
    assert replay["repair"] == [] and replay["agent"] is None
    env = GoverningEnv()
    opening, _ = env.reset(seed, member=replay["member"])
    assert replay["initial"] == opening
    (selection,) = replay["localization"]
    assert selection == transition(env, selection["action"])
    assert selection["observation"]["event"] == "miss" and selection["terminated"]
    for agent in scores["agents"].values():
        assert agent["episodes"] == 2 and agent["pairs"] == agent["graded"] == 0
        assert agent["cited"] == agent["consumers_checked"] == agent["max_repair_actions"] == 0


def test_repair_budget_exhaustion_replays_the_tenth_action(frozen_inputs, monkeypatch):
    def repeat_inspection(env, report, *policies):
        component = report["data"]["links"][0]["component"]
        for _ in range(10):
            _, _, _, truncated, _ = env.step({"type": "inspect", "component": component})
        assert truncated
        raise ValueError("Repair ended before submission.")

    monkeypatch.setattr(governing_learning, "repair", repeat_inspection)
    scores, _, replay = study.compare(*frozen_inputs, seeds=[study.TEST.start])
    assert replay["phase"] == "repair" and replay["replayed"]
    assert (replay["agent"], replay["member"]) == ("frozen", "a")
    assert len(replay["repair"]) == 10 and replay["repair"][-1]["truncated"]
    assert all(not step["truncated"] for step in replay["repair"][:-1])
    for agent in scores["agents"].values():
        assert agent["max_repair_actions"] == 10
        assert agent["submitted"] == agent["graded"] == agent["pairs"] == 0


@pytest.mark.parametrize("fault", ["alternate_contract", "missing_citation", "shared_override"])
def test_first_failure_is_a_native_replay_and_loses_only_its_pair(
    frozen_inputs, monkeypatch, fault
):
    # Target B on a later local-override layout. The frozen agent fails first, then
    # the scale-trained agent independently encounters the identical public schema.
    first = study.TEST.start
    locator, _, _ = frozen_inputs
    for seed in (first + 2, first + 3):
        schema, scope = active_schema(seed, "b", locator)
        if scope == "local":
            break
    assert scope == "local"
    cls = governing_learning.GoverningInvestigator
    if fault == "alternate_contract":
        select = cls.select

        def choose_alternate(self, record):
            if record.get("active_schema") == schema:
                with patch.object(
                    self, "link_row", {"same_schema": [1, -1], "different_schema": [1, 1]}
                ):
                    return select(self, record)
            return select(self, record)

        monkeypatch.setattr(cls, "select", choose_alternate)
    else:
        original_patch = cls.patch

        def change_submission(self, report, binding, record):
            owner, edit = original_patch(self, report, binding, record)
            if self.governing_decision["active_schema"] == schema:
                if fault == "missing_citation":
                    edit = {key: value for key, value in edit.items() if key != "citation"}
                else:
                    owner = "shared"
            return owner, edit

        monkeypatch.setattr(cls, "patch", change_submission)

    scores, cases, replay = study.compare(*frozen_inputs, seeds=[first, seed])
    failed = scores["first_failure"]
    assert (failed["seed"], failed["phase"], failed["agent"], failed["member"]) == (
        seed,
        "repair",
        "frozen",
        "b",
    )
    assert all(replay[key] == failed[key] for key in ("seed", "phase", "agent", "member"))
    assert replay["replayed"]
    env = GoverningEnv()
    opening, _ = env.reset(seed, member="b")
    assert replay["initial"] == opening
    for step in replay["localization"] + replay["repair"]:
        actual = transition(env, step["action"])
        assert all(step[key] == value for key, value in actual.items())
    grade = actual["observation"]["data"]
    assert actual["terminated"] and not actual["truncated"] and not grade["passed"]
    assert grade["citation_correct"] == (fault == "shared_override")
    assert grade["behavioral_passed"] == (fault == "missing_citation")
    assert grade["sibling_regressions"] == int(fault == "shared_override")
    assert len(replay["repair"]) == 10
    for name, agent in scores["agents"].items():
        assert agent["pairs"] == 1 and agent["verified"] == 3
        assert agent["cited"] == (4 if grade["citation_correct"] else 3)
        assert agent["consumer_regressions"] == grade["sibling_regressions"]
        members = cases[-1]["agents"][name]
        assert members["a"]["success"] and not members["b"]["success"]
