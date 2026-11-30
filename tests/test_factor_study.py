"""Audit the pretraining order, masked comparison and preserved prior-suite transcripts."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from patchwork_lab import factor_learning
from patchwork_lab import factor_study as study
from patchwork_lab.localization_study import transition

ROOT = Path(__file__).resolve().parents[1]


def records():
    report = json.loads((ROOT / "benchmarks/factor-v1.json").read_bytes())
    js = (ROOT / "site/factor-data.js").read_text()
    return report, json.loads(js.removeprefix("globalThis.PATCHWORK_FACTOR = ").removesuffix(";\n"))


def test_matched_mixed_cases_recover_totals_and_sealed_baseline():
    r, web = records()
    assert r["scores"] == web["scores"]
    cases = r["cases"]["mixed"]
    assert [c["seed"] for c in cases] == list(study.TEST)
    assert Counter(c["defect"] for c in cases) == {"direction": 32, "factor": 32}
    assert set(factor_learning.TRAIN).isdisjoint(study.TEST)
    assert all(set(study.TEST).isdisjoint(s) for s in study.edit_study.TEST.values())
    seals = {}
    failed = []
    for case in cases:
        assert case["bound"]["exports_verified"] == 1000 and case["bound"]["max_checks"] <= 10
        assert all(x["success"] and not x["sibling_regressions"] for x in case["control"])
        seals[case["seed"]] = {}
        for agent in study.AGENTS:
            seals[case["seed"]][agent] = []
            for member, row in zip(study.MEMBERS, case["agents"][agent], strict=True):
                assert row["member"] == member
                b = row["baseline"]
                seals[case["seed"]][agent].append(
                    dict(
                        member=member,
                        success=b["success"],
                        transcript_sha256=b["transcript_sha256"],
                    )
                )
                for arm in study.ARMS:
                    if not row[arm]["success"]:
                        failed.append(study.failure_key(case["seed"], agent, member, arm))
    assert study.digest(seals) == r["baseline_pretraining"]["transcripts_sha256"]
    assert failed[0] == r["scores"]["first_failure"]
    assert (
        next((f for f in failed if f["arm"] == "updated"), None)
        == r["scores"]["first_updated_failure"]
    )
    assert (
        next((f for f in failed if f["arm"] == "masked"), None)
        == r["scores"]["first_masked_failure"]
    )
    for agent in study.AGENTS:
        for arm in study.ARMS:
            for defect in ("factor", "direction"):
                subset = [c for c in cases if c["defect"] == defect]
                scores = r["scores"]["mixed"]["by_defect"][defect]["agents"][agent][arm]
                paired = [c["agents"][agent] for c in subset]
                assert scores == study.edit_study.summarize(paired, arm)
    example = r["scores"]["mixed"]["ambiguity_example"]
    assert example["seed"] == next(c["seed"] for c in cases if c["ambiguous_witness"])
    assert len(example["witness_factors"]) > 1
    assert all(example["reading"] // f == example["expected"] for f in example["witness_factors"])


def test_factor_adapters_and_prior_native_suites_are_bound_to_their_releases():
    r, _ = records()
    locator, models, directions, old = study.released(ROOT)
    metadata = json.loads((ROOT / "benchmarks/factor-run.json").read_bytes())
    for path, fingerprint in metadata["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == fingerprint
    for agent in study.AGENTS:
        adapter = json.loads((ROOT / f"benchmarks/factor-checkpoints/{agent}.json").read_bytes())
        assert adapter["base_checkpoint_sha256"] == study.digest(models[agent])
        assert adapter["direction_checkpoint_sha256"] == study.digest(directions[agent])
        assert adapter["locator_sha256"] == study.digest(locator)
        assert study.digest(adapter) == r["agents"][agent]["factor_checkpoint_sha256"]
        assert adapter["training"]["manifest_sha256"] == study.digest(list(factor_learning.TRAIN))
    for domain in study.edit_study.TEST:
        for c, prev in zip(r["cases"][domain], old["cases"][domain], strict=True):
            for agent in study.AGENTS:
                for m, p in zip(c["agents"][agent], prev["agents"][agent], strict=True):
                    assert p["updated"] == m["baseline"] == m["updated"]
                    assert m["same_trajectory"] and m["same_grade"]


def test_reported_failure_plays_both_contract_views_through_the_native_grader():
    r, web = records()
    replay = web["replay"]
    locator, models, directions, _ = study.released(ROOT)
    member = replay["member"]
    seed = replay["seed"]
    for arm, run in replay["episodes"].items():
        env_type = study.MASKED if arm == "masked" else study.factor_env.FactorEnv
        search = study.locate(seed, env_type, locator)
        env, initial = study.handoff(seed, member, search, env_type=env_type)
        assert initial == run["initial"]
        for step in run["trace"]:
            assert transition(env, step["action"]) == {
                k: v for k, v in step.items() if k != "decision"
            }
        assert run["trace"][-1]["observation"]["data"] == run["grade"]
    example = replay["masked_example"]
    agent = example["agent"]
    adapter = json.loads((ROOT / f"benchmarks/factor-checkpoints/{agent}.json").read_bytes())
    assert example["seed"] == r["scores"]["first_masked_failure"]["seed"]
    for arm in ("updated", "masked"):
        env_type = study.MASKED if arm == "masked" else study.factor_env.FactorEnv
        lookup = study.locate(example["seed"], env_type, locator)
        env, initial = study.handoff(example["seed"], example["member"], lookup, env_type=env_type)
        native = factor_learning.repair(env, initial, models[agent], directions[agent], adapter)
        compact = example["episodes"][arm]
        assert compact["action"] == native["trace"][-1]["action"]
        assert compact["grade"] == {k: native["grade"][k] for k in compact["grade"]}
    assert example["episodes"]["masked"]["grade"]["examples"]


def test_no_failure_subset_has_no_replay():
    r, _ = records()
    locator, models, directions, _ = study.released(ROOT)
    adapters = {
        a: json.loads((ROOT / f"benchmarks/factor-checkpoints/{a}.json").read_bytes())
        for a in study.AGENTS
    }
    seed = next(c["seed"] for c in r["cases"]["mixed"] if c["defect"] == "direction")
    seals = study.before_training(models, directions, locator, [seed])
    _, first, replay = study.evaluate_mixed(
        models, directions, adapters, locator, seals, factor_learning.repair
    )
    assert all(f is None for f in first.values()) and replay is None
