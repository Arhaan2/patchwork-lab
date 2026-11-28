from copy import deepcopy

import pytest

from patchwork_lab.learning import PolicyRng
from patchwork_lab.trace_env import BUDGET, MEMBERS, TraceEnv
from patchwork_lab.trace_learning import cases, empty, evaluate, fit, replay, run


def test_whole_quartets_stay_in_one_split_and_training_is_guarded():
    seen = set()
    for split in ("train", "validation", "test"):
        sequence = cases(100, split)
        for i in range(0, len(sequence), 4):
            group = sequence[i : i + 4]
            seed = group[0][0]
            assert seed not in seen
            assert {s for s, _ in group} == {seed}
            assert {m for _, m in group} == set(MEMBERS)
            seen.add(seed)
        if split != "train":
            table = empty()
            with pytest.raises(ValueError, match="training episode"):
                run(*sequence[0], table, rng=PolicyRng(17))
            assert table == empty()
    assert seen == set(range(100))


def test_every_credit_comes_from_the_one_selected_trajectory():
    seed, member = cases(100, "train")[0]
    table = empty()
    episode = run(seed, member, table, trace=True, rng=PolicyRng(17))
    assert len(episode["trace"]) == BUDGET
    rewards = [round(r["reward"] * 100) for r in episode["trace"]]
    assert sum(rewards) == episode["return_cents"]
    keys = (
        "export",
        "configuration",
        "records",
        "owner:" + episode["owner_cue"],
        "edit:" + episode["edit_cue"],
    )
    expected = empty()
    for i, (key, action) in enumerate(zip(keys, episode["decisions"], strict=True)):
        expected[key][action] = [1, sum(rewards) if i < 3 else rewards[-1]]
    assert table == expected


@pytest.fixture(scope="module")
def trained():
    return fit()


def test_frozen_evaluation_diagnoses_missing_evidence_and_preserves_checkpoint(trained):
    before = deepcopy(trained)
    result = evaluate(trained, include_cases=True)
    assert trained == before
    policies = result["policies"]
    trained_metrics = policies["trained"]
    assert trained_metrics["all_four"] == 86 and trained_metrics["verified"] == 344
    assert trained_metrics["healthy_regressions"] == 0
    assert policies["reference"] == trained_metrics
    assert policies["no_source_evidence"]["wrong_owner"] == 0
    assert policies["no_source_evidence"]["wrong_edit"] == 172
    assert policies["no_owner_evidence"]["wrong_edit"] == 0
    assert policies["no_owner_evidence"]["wrong_owner"] == 172
    assert policies["untrained"]["unsupported_evidence"] == 344
    cases_out = [case for case in result["cases"] if case["policy"] == "trained"]
    assert [(c["seed"], c["member"]) for c in cases_out] == cases(1000, "test")


def test_cold_and_trained_episodes_replay_in_the_live_environment(trained):
    for model in (fit(episodes=0), trained):
        quartet = replay(model, 27)["members"]
        assert [r["member"] for r in quartet] == list(MEMBERS)
        assert all(r["initial"] == quartet[0]["initial"] for r in quartet)
        for episode in quartet:
            env = TraceEnv(budget=BUDGET)
            assert env.reset(27, episode["member"])[0] == episode["initial"]
            for entry in episode["trace"]:
                assert env.step(entry["action"]) == tuple(
                    entry[k] for k in ("observation", "reward", "terminated", "truncated", "info")
                )
            assert [f["kind"] for f in episode["frames"][-3:]] == ["owner", "edit", "verdict"]
            assert episode["frames"][-3]["scope"] == episode["scope"]
            assert episode["frames"][-2]["edit"] == episode["edit"]


def test_malformed_checkpoint_and_training_prefix_rejected(trained):
    with pytest.raises(ValueError, match="prefix"):
        fit(episodes=-1)
    altered = deepcopy(trained)
    altered["policy"]["owner:same"][0][1] += 1
    with pytest.raises(ValueError, match="reward"):
        evaluate(altered)
