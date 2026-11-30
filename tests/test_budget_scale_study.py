"""Exercise replay priority and reproduce the featured matched synthetic export searches."""

import json
from pathlib import Path

import pytest

from patchwork_lab import budget_scale_study as study
from patchwork_lab.group_choice_env import GroupChoiceEnv

ROOT = Path(__file__).resolve().parents[1]


def test_later_failure_overrides_an_earlier_saving(monkeypatch):
    failure = dict(phase="repair", locator="halving", agent="fresh", member="b")
    seeds = list(study.TEST[:3])

    def episode(seed, models, checkpoint):
        locators = {
            name: dict(
                located=True,
                checks=9 if name == "guarded" and seed == seeds[0] else 10,
                remaining=1,
                repairs={a: {"pairs": 1} for a in study.scale.AGENTS},
            )
            for name in study.pilot.LOCATORS
        }
        return (
            dict(
                seed=seed,
                failure=failure if seed != seeds[0] else None,
                first_different_check=9 if seed == seeds[0] else None,
                checks_saved=int(seed == seeds[0]),
                locators=locators,
            ),
            {},
            {},
        )

    monkeypatch.setattr(study, "evaluate_pair", episode)
    monkeypatch.setattr(study, "verify_saving", lambda *args: None)
    monkeypatch.setattr(
        study, "capture", lambda case, locations, repairs, selection: (case["seed"], selection)
    )
    scores, replay = study.compare({}, {}, seeds)
    assert replay == (seeds[1], "first_failure")
    assert scores["first_failure"] == dict(seed=seeds[1], **failure)
    assert scores["first_saving"] == dict(seed=seeds[0], check=9)
    for invalid in ((), [9000], [seeds[0], seeds[0]], list(reversed(seeds))):
        with pytest.raises(ValueError, match="evaluation window"):
            study.compare({}, {}, invalid)


def test_failure_can_occur_in_either_members_repair_or_before_handoff():
    locations = {n: dict(located=True, remaining=["one"]) for n in study.pilot.LOCATORS}
    repairs = {
        n: {
            agent: dict(
                members=[dict(member=m, success=True, sibling_regressions=0) for m in study.MEMBERS]
            )
            for agent in study.scale.AGENTS
        }
        for n in study.pilot.LOCATORS
    }
    assert study.first_failure(locations, repairs) is None
    repairs["halving"]["fresh"]["members"][1]["success"] = False
    assert study.first_failure(locations, repairs) == dict(
        phase="repair", locator="halving", agent="fresh", member="b"
    )
    locations["guarded"].update(located=False, remaining=["one", "two"])
    assert study.first_failure(locations, repairs) == dict(
        phase="location", locator="guarded", agent=None, member=None
    )


def test_featured_replay_matches_all_eight_public_repair_episodes():
    raw = (ROOT / "site/budget-scale-data.js").read_text()
    data = json.loads(raw.removeprefix("globalThis.PATCHWORK_BUDGET_SCALE = ").removesuffix(";\n"))
    report = json.loads((ROOT / "benchmarks/budget-scale-v1.json").read_text())
    assert (
        data["locator"] == json.loads((ROOT / "benchmarks/budget-v1.json").read_text())["locator"]
    )
    cases = report["scores"]["cases"]
    assert [row["seed"] for row in cases] == list(study.TEST)
    first_failure = next((r for r in cases if r["failure"]), None)
    first_winner = next((r for r in cases if r["checks_saved"] > 0 and not r["failure"]), None)
    expected = first_failure or first_winner
    replay = data["replay"]
    if expected is None:
        assert replay is None
        return
    assert replay["seed"] == expected["seed"]
    assert replay["selection"] == ("first_failure" if first_failure else "first_safe_saving")
    assert replay["checks_saved"] == expected["checks_saved"]
    for name, path in replay["locators"].items():
        assert [s["group"] for s in path["checks"]] == expected["locators"][name]["groups"]
        for agent, pair in path["agents"].items():
            assert path["repairs"][agent] == study.group.repair_scores(pair)
            assert [m["member"] for m in pair["members"]] == list(study.MEMBERS)
            for member in pair["members"]:
                env = GroupChoiceEnv()
                view, _ = env.reset(replay["seed"], member=member["member"])
                cohorts = view["data"]["cohorts"]
                for s in path["checks"]:
                    candidates = view["data"]["candidates"]
                    offered = next(o for o in view["data"]["options"] if o["group"] == s["group"])
                    size = offered["count"]
                    assert (size, len(candidates) - size) == (
                        s["tested_count"],
                        s["complement_count"],
                    )
                    assert (
                        max(size, len(candidates) - size)
                        <= s["capacity"]
                        == 2 ** (view["remaining"] - 1)
                    )
                    view = env.step(dict(type="check_group", group=s["group"]))[0]
                    assert view["data"]["failed"] == s["failed"]
                    assert len(view["data"]["candidates"]) == s["retained_count"]
                    if len(candidates) <= 8:
                        tested = (
                            candidates[: len(candidates) // 2]
                            if s["group"] == "half"
                            else [i for i in candidates if i in cohorts[s["group"]]]
                        )
                        assert tested == s["tested_exports"]
                        assert view["data"]["candidates"] == s["retained_exports"]
                view = env.step(dict(type="select_export", component=path["export"]))[0]
                assert (view["event"] == "report") == path["located"]
                if not path["located"]:
                    assert not member["success"] and not member["trace"]
                    continue
                assert view == member["initial"]
                for transition in member["trace"]:
                    actual = study.previous.transition(env, transition["action"])
                    assert all(transition[key] == value for key, value in actual.items())
                assert member["success"] == actual["observation"]["data"]["passed"]
    if not first_failure:
        index = replay["focus_check"] - 1
        chosen = replay["locators"]["guarded"]["checks"][index]
        half = replay["locators"]["halving"]["checks"][index]
        assert chosen["group"] != half["group"] == "half"
        assert replay["clue"]["signal"] != "none" and replay["checks_saved"] > 0
