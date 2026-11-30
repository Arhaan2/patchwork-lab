"""Check the actual paired outcomes, replay provenance and prior-suite preservation."""

import hashlib
import json
from pathlib import Path

from patchwork_lab import governing_study as study
from patchwork_lab.localization_study import transition

ROOT = Path(__file__).resolve().parents[1]


def report():
    return json.loads((ROOT / "benchmarks/governing-v1.json").read_bytes())


def browser():
    js = (ROOT / "site/governing-data.js").read_text()
    return json.loads(js.removeprefix("globalThis.PATCHWORK_GOVERNING = ").removesuffix(";\n"))


def test_held_out_pair_outcomes_seal_pretraining_and_reconstruct_counts():
    release = report()
    cases = release["cases"]["governing"]
    seals = json.loads((ROOT / "benchmarks/governing-baseline.json").read_bytes())
    assert [case["seed"] for case in cases] == [s["seed"] for s in seals] == list(study.TEST)
    assert set(study.TEST).isdisjoint(study.governing_learning.TRAIN)
    assert release["baseline_pretraining"] == dict(
        episodes=256, transcripts_sha256=study.digest(seals)
    )
    assert release["scores"] == browser()["scores"]
    failures = []
    for case, seal in zip(cases, seals, strict=True):
        assert case["checks"] <= case["bound"]["max_checks"] == 10
        assert case["bound"]["exports_verified"] == 1000
        assert {c["expected_factor"] for c in case["control"].values()} == {1000, 1024}
        for agent in study.AGENTS:
            paired = case["agents"][agent]
            assert [r["member"] for r in paired] == list(study.MEMBERS)
            for row in paired:
                member = row["member"]
                control = case["control"][member]
                baseline = row["baseline"]
                assert seal["agents"][agent][member] == {
                    k: baseline[k] for k in ("success", "transcript_sha256")
                }
                for arm in study.ARMS:
                    result = row[arm]
                    assert result["identified"] == (
                        result["inspected_contract"] == control["expected_contract"]
                    )
                    assert result["cited"] == (result["citation"] == control["expected_contract"])
                    assert result["edit_correct"] == (
                        result["factor"] == control["expected_factor"]
                    )
                    assert result["behavioral_passed"] == (result["failures"] == 0)
                    assert result["success"] == (
                        result["behavioral_passed"] and result["cited"] and result["route_complete"]
                    )
                    assert result["repair_actions"] <= 10
                    if not result["success"]:
                        failures.append(study.failure_key(case["seed"], agent, member, arm))
    assert release["scores"]["first_failure"] == (failures[0] if failures else None)
    assert release["scores"]["first_updated_failure"] == next(
        (f for f in failures if f["arm"] == "updated"), None
    )
    assert release["scores"]["governing"] == study.scores(cases)


def test_replay_covers_both_arms_and_both_members_with_executable_native_actions():
    recorded = browser()["replay"]
    locator, _, _ = study.released(ROOT)
    search = study.factor_study.locate(recorded["seed"], study.governing_env.GoverningEnv, locator)
    assert recorded["localization"] == study.search_view(search)
    for member, runs in recorded["members"].items():
        for arm, run in runs.items():
            env, initial = study.handoff(
                recorded["seed"], member, search, env_type=study.governing_env.GoverningEnv
            )
            assert initial == run["initial"]
            for step in run["trace"]:
                actual = transition(env, step["action"])
                assert all(value == step[key] for key, value in actual.items())
            grade = actual["observation"]["data"]
            assert actual["terminated"] and grade == run["grade"]
            view = recorded["decisions"][member]
            assert (view["expected_contract"], view["expected_factor"]) == (
                grade["expected_contract"],
                grade["expected_factor"],
            )
            if arm != "control":
                assert view[arm] == study.decision(run)
                assert view[arm]["boundary"] == {
                    "reading": 1023,
                    "expected": 1023 // grade["expected_factor"],
                    "actual": 1023 // grade["factor"],
                }
    a, b = [recorded["decisions"][m] for m in study.MEMBERS]
    assert a["options"] == b["options"] and a["active_schema"] != b["active_schema"]
    assert recorded["reading"] // a["expected_factor"] == recorded["expected"]
    assert recorded["reading"] // b["expected_factor"] == recorded["expected"]


def test_archived_native_transcripts_and_policy_file_fingerprints():
    release = report()
    locator, parents, archive = study.released(ROOT)
    for agent in study.AGENTS:
        adapter = json.loads((ROOT / f"benchmarks/governing-checkpoints/{agent}.json").read_bytes())
        for key in (
            "base_checkpoint_sha256",
            "direction_checkpoint_sha256",
            "factor_checkpoint_sha256",
        ):
            assert adapter[key] == release["agents"][agent][key]
        assert study.digest(adapter) == release["agents"][agent]["governing_checkpoint_sha256"]
        assert study.digest(locator) == release["locator_sha256"] == adapter["locator_sha256"]
        assert study.digest(parents[agent][2]) == adapter["factor_checkpoint_sha256"]
        assert adapter["training"]["manifest_sha256"] == study.digest(
            list(study.governing_learning.TRAIN)
        )
    meta = json.loads((ROOT / "benchmarks/governing-run.json").read_bytes())
    for path, fingerprint in meta["artifact_sha256"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == fingerprint
    for domain, (_, seeds) in study.PRIOR.items():
        cases = release["cases"][domain]
        assert [case["seed"] for case in cases] == list(seeds)
        for agent in study.AGENTS:
            rows = [case["agents"][agent] for case in cases]
            for pair, old_case in zip(rows, archive["cases"][domain], strict=True):
                for old in old_case["agents"][agent]:
                    assert (
                        old["updated"]["transcript_sha256"]
                        == pair[old["member"]]["transcript_sha256"]
                    )
            result = release["scores"]["legacy"][domain]["agents"][agent]
            assert result["archived_transcripts"] == 2 * len(rows)
            assert result["pairs"] == sum(all(m["success"] for m in pair.values()) for pair in rows)
            assert result["consumer_regressions"] == sum(
                m["sibling_regressions"] for pair in rows for m in pair.values()
            )
