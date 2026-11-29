"""Real locator decisions, held-out scoring and both failure phases reproduce."""

from copy import deepcopy

import pytest

from patchwork_lab import consumer_learning, revision_learning
from patchwork_lab import localization_study as study
from patchwork_lab.localization_env import LocalizationEnv


@pytest.fixture(scope="module")
def released():
    return study.scale.released_checkpoint()


def test_fitting_uses_terminal_feedback_and_records_first_actual_training_miss():
    # Reverse the Boolean encoding only. A fitted locator must now learn the opposite mapping.
    class InvertedFlagEnv(LocalizationEnv):
        def step(self, action):
            obs, reward, done, trunc, info = super().step(action)
            if obs["event"] == "group_check":
                obs["data"]["failed"] = not obs["data"]["failed"]
            return obs, reward, done, trunc, info

    seeds = range(5000, 5008)
    model, miss = study.fit_locator(seeds)
    inverted, _ = study.fit_locator(seeds, InvertedFlagEnv)
    assert model["policy"] == {"pass": "complement", "fail": "tested"}
    assert inverted["policy"] == {"pass": "tested", "fail": "complement"}
    assert max(row["terminal_reward"] for row in model["trials"]) == len(seeds)
    assert model["training"]["episodes"] == 4 * len(seeds)
    assert miss["seed"] == 5000 and miss["policy"] == model["trials"][0]["policy"]
    assert miss["agents"] == {} and miss["localization"]["selection"]["terminated"]
    assert miss["localization"]["selection"]["observation"]["event"] == "miss"
    number = miss["first_failure"]["check"]
    assert number and miss["localization"]["checks"][number - 1]["failures"] == 0
    with pytest.raises(ValueError, match="training"):
        study.fit_locator([4000])


def test_shared_failed_locator_cannot_bypass_handoff_for_either_agent(released):
    # Both repair policies are the released investigator; this diagnostic fixture deliberately
    # decodes the Boolean the wrong way to exercise a failure path in the benchmark.
    models = dict.fromkeys(study.scale.AGENTS, released)
    bad_locator = {"pass": "tested", "fail": "complement"}
    score, replay = study.compare(models, bad_locator, range(4000, 4002))
    assert score["located_layouts"] == 0 and score["head_to_head"]["neither"] == 2
    assert replay["seed"] == 4000 and replay["selection"] == "first_failure"
    assert replay["first_failure"]["phase"] == "localization"
    assert replay["first_failure"]["check"] == 1 and replay["first_failure"]["member"] == "a"
    assert replay["localization"]["selection"]["observation"]["event"] == "miss"
    for name in models:
        stats = score["policies"][name]
        assert stats["known_export_repairs"] == stats["episodes"] == 4
        assert stats["end_to_end_repairs"] == stats["repair_success_given_localized"] == 0
        assert stats["behavioral_checks"] == 0
        for member in replay["agents"][name]["members"]:
            assert member["trace"] == [] and member["localized"] is False


def test_correct_locator_with_failing_repair_archives_first_genuine_submission(released):
    models = {
        "frozen": released,
        "fresh": {"policy": revision_learning.empty(consumer_learning.ROWS)},
    }
    original = deepcopy(models)
    score, replay = study.compare(
        models, {"pass": "complement", "fail": "tested"}, range(4000, 4003)
    )
    assert score["located_layouts"] == 3
    assert score["policies"]["frozen"]["both_repaired"] == 3
    assert score["policies"]["fresh"]["both_repaired"] < 3
    first = replay["first_failure"]
    assert first["phase"] == "repair" and first["agent"] == "fresh"
    defect = next(m for m in replay["agents"]["fresh"]["members"] if m["member"] == first["member"])
    assert not defect["success"] and defect["localized"] and len(defect["trace"]) == 9
    assert replay["localization"]["selection"]["observation"] == defect["initial"]
    assert first["seed"] == next(
        c["seed"] for c in score["cases"] if not all(c["agents"]["fresh"]["end_to_end"])
    )
    assert original == models


def test_two_repair_checkpoints_use_identical_observed_localization_prefix(released):
    models = dict.fromkeys(study.scale.AGENTS, released)
    scores, replay = study.compare(
        models, {"pass": "complement", "fail": "tested"}, range(4000, 4002)
    )
    assert scores["head_to_head"]["both"] == 2 and scores["first_failure"] is None
    assert replay["seed"] == 4000 and replay["selection"] == "first_success"
    locator = replay["localization"]
    assert study.scale.digest(locator) == scores["cases"][0]["locator_trace_sha256"]
    assert replay["agents"]["frozen"]["members"] == replay["agents"]["fresh"]["members"]
    for member in replay["agents"]["fresh"]["members"]:
        env, named = study.handoff(replay["seed"], member["member"], locator)
        assert named == member["initial"]
        for step in member["trace"]:
            response = study.transition(env, step["action"])
            assert response == {k: step[k] for k in response}
        assert member["success"] and member["trace"][-1]["info"]["success"]
    with pytest.raises(ValueError, match="held-out"):
        study.compare(models, {"pass": "complement", "fail": "tested"}, [5000])
