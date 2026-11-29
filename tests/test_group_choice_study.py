"""Check public-feedback fitting, budget comparisons and the paired replay selection."""

from copy import deepcopy

import pytest

from patchwork_lab import group_choice_study as study
from patchwork_lab.group_choice_env import GroupChoiceEnv


@pytest.mark.parametrize("budget", range(5))
def test_cost_prediction_matches_independently_enumerated_target_positions(budget):
    masses = [6, 19, 3, 19, 2, 1, 7]
    checks = missed = 0
    for target, mass in enumerate(masses):
        remaining = list(range(len(masses)))
        steps = 0
        while len(remaining) > 1 and steps < budget:
            tested = remaining[: len(remaining) // 2]
            remaining = tested if target in tested else remaining[len(tested) :]
            steps += 1
        selected = max(remaining, key=masses.__getitem__)
        checks += steps * mass
        missed += int(selected != target) * mass
    assert study.bisect_cost(masses, budget) == (checks, missed)


def test_checkpoint_is_fitted_from_public_feedback_on_separate_batches():
    class ReversedCheck(GroupChoiceEnv):
        def step(self, action):
            obs, reward, done, trunc, info = super().step(action)
            if obs["event"] == "group_check":
                obs["data"]["failed"] = not obs["data"]["failed"]
            return obs, reward, done, trunc, info

    seeds = range(7000, 7024)
    normal = study.fit_locator(seeds)
    reversed_ = study.fit_locator(seeds, ReversedCheck)
    for name, stats in normal["groups"].items():
        assert stats["batches"] > 0
        assert reversed_["groups"][name]["hits"] == stats["batches"] - stats["hits"]
        data, _ = GroupChoiceEnv().reset(7000)
        batch = data["data"] | {"clue": {"signal": name}}
        weights = study.export_weights(batch, normal)
        assert sum(weights[c] for c in batch["cohorts"][name]) / sum(
            weights.values()
        ) == pytest.approx((stats["hits"] + 1) / (stats["batches"] + 2))
    assert sum(s["batches"] for s in normal["groups"].values()) + normal["neutral_batches"] == 24
    with pytest.raises(ValueError, match="training"):
        study.fit_locator([8000])
    with pytest.raises(ValueError, match="held-out"):
        study.compare({}, normal, [7000])


def test_recorded_fork_and_first_miss_reproduce_both_repair_agents_through_public_actions():
    checkpoint = study.fit_locator()
    models = study.previous.repair_checkpoints()
    before = deepcopy((models, checkpoint))
    scores, featured, miss = study.compare(models, checkpoint, range(8000, 8019))
    assert (models, checkpoint) == before
    first = next(c for c in scores["cases"] if c["first_divergent_check"])
    assert (featured["seed"], featured["divergence"]["check"]) == (
        first["seed"],
        first["first_divergent_check"],
    )
    assert miss["seed"] == next(
        c["seed"] for c in scores["cases"] if not c["locators"]["trained"]["located"]
    )
    for tag in study.LOCATORS:
        rows = [c["locators"][tag] for c in scores["cases"]]
        s = scores["locators"][tag]
        assert s["checks"] == sum(row["checks"] for row in rows)
        assert s["located"] == sum(row["located"] for row in rows)
        assert s["unresolved_selections"] == sum(row["remaining"] > 1 for row in rows)
    for capture in (featured, miss):
        a, b = (capture["locators"][n] for n in study.LOCATORS)
        assert a["initial"] == b["initial"]
        i = capture["divergence"]["check"] - 1
        for trained, baseline in zip(a["checks"][:i], b["checks"][:i], strict=True):
            assert (
                trained["tested"] == baseline["tested"]
                and trained["observation"] == baseline["observation"]
            )
        assert a["checks"][i]["before"] == b["checks"][i]["before"]
        assert set(a["checks"][i]["tested"]) != set(b["checks"][i]["tested"])
        for path in (a, b):
            for name in models:
                for member in path["agents"][name]["members"]:
                    env, gate = study.previous.handoff(
                        capture["seed"], member["member"], path, env_type=GroupChoiceEnv
                    )
                    if path["located"]:
                        assert gate == member["initial"]
                        for step in member["trace"]:
                            actual = study.previous.transition(env, step["action"])
                            assert all(actual[k] == v for k, v in step.items() if k in actual)
                        assert member["success"]
                    else:
                        assert (
                            gate["event"] == "miss"
                            and member["trace"] == []
                            and not member["success"]
                        )
                        with pytest.raises(RuntimeError):
                            env.step({"type": "inspect", "component": "irrelevant"})
    assert scores["clue_blind"]["located"] == scores["layouts"]
    assert scores["clue_blind"]["checks"] == scores["locators"]["halving"]["checks"]
