"""Second-clue exposure, public calibration, frozen weights and the JSON Lines gate."""

import io
import json
from fractions import Fraction

import pytest

from patchwork_lab import group_choice_study as groups
from patchwork_lab import membership_policy as one
from patchwork_lab import two_clue_policy as two
from patchwork_lab.__main__ import cli
from patchwork_lab.group_choice_env import GroupChoiceEnv


@pytest.mark.parametrize(
    ("seed", "first", "second"),
    [
        (17000, "none", "none"),
        (17001, "revision", "none"),
        (17005, "revision", "schedule"),
        (17008, "schedule", "revision"),
    ],
)
def test_additional_report_is_the_only_public_batch_change(seed, first, second):
    previous, previous_info = GroupChoiceEnv().reset(seed)
    full, info = two.TwoClueEnv().reset(seed)
    assert full == two.TwoClueEnv().reset(seed, "b")[0]
    masked, masked_info = two.TwoClueEnv(mask_secondary=True).reset(seed, "b")
    assert info == previous_info == masked_info
    assert full["data"]["clue"]["signal"] == first
    assert full["data"].pop("secondary_clue")["signal"] == second
    assert masked["data"].pop("secondary_clue") == {
        "signal": "none",
        "label": "No second batch report is available.",
    }
    assert full == previous == masked


def test_calibration_only_uses_public_halving_and_confirmed_selection():
    class PublicInterface:
        def reset(self, seed, member):
            self.env = two.TwoClueEnv()
            return self.env.reset(seed, member)

        def step(self, action):
            assert action["type"] == "select_export" or action == {
                "type": "check_group",
                "group": "half",
            }
            return self.env.step(action)

    seeds = two.TRAIN[:12]
    frozen = two.fit_secondary(seeds, env_type=PublicInterface)
    # Independently re-identify each labeled export using the existing frozen policy.
    expected = {first: {} for first in groups.SIGNALS}
    neutral = 0
    for seed in seeds:
        env = two.TwoClueEnv()
        opening, _ = env.reset(seed)
        data = opening["data"]
        first = data["clue"]["signal"]
        if first == "none":
            neutral += 1
            continue
        target = one.locate(env, opening, primary_fixture())["export"]
        other = next(group for group in groups.SIGNALS if group != first)
        cell = "".join(str(int(target in data["cohorts"][group])) for group in (first, other))
        row = expected[first].setdefault(cell, {"batches": 0, "flagged": 0})
        row["batches"] += 1
        row["flagged"] += data["secondary_clue"]["signal"] == other
    assert frozen["neutral_batches"] == neutral
    assert frozen["training"]["layouts"] == len(seeds)
    for first, cells in frozen["groups"].items():
        assert set(cells) == {"00", "01", "10", "11"}
        for cell, item in cells.items():
            assert expected[first].get(cell, {"batches": 0, "flagged": 0}) == item
    for forbidden in ([], [seeds[0]] * 2, [two.TRAIN.stop]):
        with pytest.raises(ValueError, match="calibration"):
            two.fit_secondary(forbidden)


def primary_fixture():
    return {
        "groups": {kind: {"batches": 20, "hits": 15} for kind in groups.SIGNALS},
        "prior_hits": 1,
        "prior_misses": 1,
    }


def test_report_likelihood_multiplies_weights_and_preserves_ties_and_absent_reports():
    data = two.TwoClueEnv().reset(17005)[0]["data"]
    primary = primary_fixture()
    stats = {
        cell: {"batches": 7, "flagged": flags}
        for cell, flags in (("00", 2), ("01", 5), ("10", 0), ("11", 7))
    }
    secondary = {"groups": {"revision": stats}, "prior_flagged": 1, "prior_unflagged": 1}
    order = two.ordered_exports(data, primary, secondary)
    depths = dict(zip(order, one.slot_depths(len(order)), strict=True))
    weights = groups.export_weights(data, primary)
    cohorts = {key: set(ids) for key, ids in data["cohorts"].items()}
    for key in weights:
        cell = f"{int(key in cohorts['revision'])}{int(key in cohorts['schedule'])}"
        chance = Fraction(stats[cell]["flagged"] + 1, 9)
        weights[key] *= chance
    assert two.weights(data, primary, secondary) == weights
    ranked = sorted(data["exports"], key=weights.__getitem__, reverse=True)
    assigned = sorted(order, key=depths.__getitem__)
    assert assigned == ranked
    assert [depths[key] for key in assigned] == [9] * 24 + [10] * 976
    for key in (assigned[0], assigned[24], assigned[-1]):
        evidence = two.export_evidence(data, key, primary, secondary)
        assert Fraction(*evidence["combined_weight"]) == weights[key]
        assert weights[key] == Fraction(*evidence["primary_weight"]) * Fraction(
            *evidence["secondary_likelihood"]
        )
    absent = two.TwoClueEnv(mask_secondary=True).reset(17005)[0]["data"]
    assert two.ordered_exports(absent, primary, secondary) == one.ordered_exports(data, primary)
    assert two.ordered_exports(data, primary) == one.ordered_exports(data, primary)


@pytest.mark.parametrize("masked", [True, False])
def test_json_lines_replays_public_locator_to_same_repair_gate(masked, monkeypatch, capsys):
    env = two.TwoClueEnv(mask_secondary=masked)
    opening, _ = env.reset(17005, "b")
    run = two.locate(env, opening, primary_fixture(), two.fit_secondary(two.TRAIN[:12]))
    assert run["located"] and 9 <= len(run["checks"]) <= 10
    events = [*run["checks"], run["selection"]]
    monkeypatch.setattr(
        "sys.stdin", io.StringIO("".join(json.dumps(s["action"]) + "\n" for s in events))
    )
    args = ["two-clue", "agent", "--seed", "17005", "--member", "b"]
    assert cli([*args, *(["--mask-secondary"] if masked else [])]) == 0
    first, *steps = map(json.loads, capsys.readouterr().out.splitlines())
    assert first["observation"] == opening
    for actual, logged in zip(steps, events, strict=True):
        assert actual == {key: logged[key] for key in actual}
