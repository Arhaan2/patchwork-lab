"""Audit the paired pilot, both complete search trees and the recorded native repairs."""

import json
from collections import Counter
from pathlib import Path

import pytest

from patchwork_lab import two_clue_study as study

ROOT = Path(__file__).resolve().parents[1]


def report():
    return json.loads((ROOT / "benchmarks/two-clue-v1.json").read_bytes())


def browser():
    text = (ROOT / "site/two-clue-data.js").read_text()
    return json.loads(text.removeprefix("globalThis.PATCHWORK_TWO_CLUE = ").removesuffix(";\n"))


def test_every_export_depth_matches_its_slot_and_each_real_target_cost():
    data = report()
    previous = json.loads((ROOT / "benchmarks/membership-v1.json").read_bytes())
    assert data["agents"] == previous["agents"] and data["locator"] == previous["locator"]
    primary = data["locator"]
    secondary = data["secondary_locator"].copy()
    assert secondary.pop("checkpoint_sha256") == study.scale.digest(secondary)
    assert study.scale.digest(secondary) == study.SECONDARY_DIGEST
    assert secondary["training"]["seed_manifest_sha256"] == study.scale.digest(
        list(study.policy.TRAIN)
    )
    assert set(study.policy.TRAIN).isdisjoint(study.TEST)
    scores = data["scores"]
    cases = scores["cases"]
    assert [c["seed"] for c in cases] == list(study.TEST)
    assert scores["manifest_sha256"] == study.scale.digest(list(study.TEST))
    differences = Counter()
    absent = 0
    for case in cases:
        env = study.policy.TwoClueEnv()
        opening, _ = env.reset(case["seed"])
        batch = opening["data"]
        orders = {
            "one": study.membership.ordered_exports(batch, primary),
            "two": study.policy.ordered_exports(batch, primary, secondary),
        }
        if case["secondary_signal"] == "none":
            assert orders["one"] == orders["two"] and case["absent_path_agreement"]
            absent += 1
        for arm, order in orders.items():
            # Independent of the exhaustive branch walk that created the certificate.
            depths = dict(zip(order, study.membership.slot_depths(len(order)), strict=True))
            depth_list = [(component, depths[component]) for component in batch["exports"]]
            proof = case["bound"][arm]
            assert proof["export_depths_sha256"] == study.scale.digest(depth_list)
            assert Counter(depths.values()) == {9: 24, 10: 976}
            assert proof["exports_verified"] == 1000 and proof["max_checks"] == 10
            actual = case["locators"][arm]
            assert actual["located"] and actual["remaining"] == 1
            assert actual["checks"] == depths[actual["export"]]
            assert set(actual["repairs"]) == set(study.scale.AGENTS)
            for result in actual["repairs"].values():
                assert result["episodes"] == result["started"] == 2
        delta = case["locators"]["one"]["checks"] - case["locators"]["two"]["checks"]
        assert delta == case["checks_saved"]
        assert case["change"] == {1: "promotion", 0: "unchanged", -1: "demotion"}[delta]
        differences[delta] += 1
    assert scores["movements"] == {
        "promotions": differences[1],
        "demotions": differences[-1],
        "unchanged": differences[0],
        "secondary_present": len(cases) - absent,
        "secondary_absent": absent,
        "absent_path_agreements": absent,
    }
    assert scores["paired"]["total_saved"] == differences[1] - differences[-1]
    for arm in study.LOCATORS:
        assert scores["bound"][arm]["exports_verified"] == len(cases) * 1000
        assert scores["locators"][arm]["checks"] == sum(c["locators"][arm]["checks"] for c in cases)


def test_first_changed_target_replays_every_check_and_both_member_repairs_for_each_agent():
    data = browser()
    cases = report()["scores"]["cases"]
    first = next((c for c in cases if c["checks_saved"]), None)
    replay = data["replay"]
    if first is None:
        assert replay is None and data["scores"]["first_change"] is None
        return
    assert replay["seed"] == first["seed"] == data["scores"]["first_change"]["seed"]
    assert replay["selection"] == f"first_{first['change']}"
    assert replay["focus_check"] == 9 and replay["checks_saved"] == first["checks_saved"]
    target = replay["target_export"]
    for arm, path in replay["locators"].items():
        slot = replay["slot"][arm]
        assert path["export"] == target
        assert slot["short"] == (target in slot["short_slot_exports"]) == (slot["rank"] <= 24)
        assert len(set(slot["short_slot_exports"])) == 24 and len(path["checks"]) == slot["depth"]
        assert replay["bound"][arm] == first["bound"][arm]
        assert set(path["agents"]) == set(study.scale.AGENTS)
        for agent, pair in path["agents"].items():
            assert [m["member"] for m in pair["members"]] == list(study.MEMBERS)
            for member in pair["members"]:
                env = study.policy.TwoClueEnv(mask_secondary=arm == "one")
                view, _ = env.reset(replay["seed"], member["member"])
                for check in path["checks"]:
                    action = {"type": "check_group", "group": check["group"]}
                    if action["group"] == "assigned_half":
                        action["exports"] = check["tested_exports"]
                    assert check["before_count"] == len(view["data"]["candidates"])
                    assert check["failed"] == (target in check["tested_exports"])
                    view = env.step(action)[0]
                    assert (
                        view["event"] == "group_check" and view["data"]["failed"] == check["failed"]
                    )
                    assert view["data"]["candidates"] == check["retained_exports"]
                assert view["data"]["candidates"] == [target]
                result = env.step({"type": "select_export", "component": target})[0]
                assert result == member["initial"]
                for step in member["trace"]:
                    actual = study.previous.transition(env, step["action"])
                    assert all(step[k] == v for k, v in actual.items())
                assert actual["info"]["success"] == member["success"]
            assert study.group.repair_scores(pair) == first["locators"][arm]["repairs"][agent]


def test_unchanged_pair_has_no_movement_replay_and_reused_seed_windows_are_rejected(monkeypatch):
    tied = next(case for case in report()["scores"]["cases"] if not case["checks_saved"])
    monkeypatch.setattr(study, "evaluate_pair", lambda *args: (tied, {}, {}, {}))
    scores, replay = study.compare({}, {}, {}, [tied["seed"]])
    assert scores["first_change"] is None and replay is None
    for invalid in ([], [17000], [18000, 18000], [18001, 18000], [18064]):
        with pytest.raises(ValueError, match="distinct fresh"):
            study.compare({}, {}, {}, invalid)
