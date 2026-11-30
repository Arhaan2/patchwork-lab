"""Evaluate repair selection, numeric scale replacement and dependence on the unit contract."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from functools import partial
from pathlib import Path

from . import edit_study, factor_env, membership_policy, telemetry_edit, transfer_study
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff
from .membership_study import verify_tree
from .scale_study import AGENTS, digest

FORMAT = "patchwork-contract-factor-study-v1"
TEST = range(24000, 24064)
ARMS = ("baseline", "updated", "masked")
MASKED = partial(factor_env.FactorEnv, mask_contract=True)
EDIT_DIGESTS = {
    "frozen": "adbf8c117de6634da28688cce16e7cd1828169eb75b8ea3f674f9012ea0f0ff9",
    "fresh": "862b7662f5ad7b521b70e1799eb3596f6426f6741d71d95277cf55c1e07d0d14",
}


def released(root):
    locator, models, _ = transfer_study.frozen_inputs(root)
    directions = {}
    old = json.loads((root / "benchmarks/edit-v1.json").read_bytes())
    for agent in AGENTS:
        raw = (root / f"benchmarks/edit-checkpoints/{agent}.json").read_bytes()
        directions[agent] = json.loads(raw)
        if not (
            hashlib.sha256(raw).hexdigest()
            == digest(directions[agent])
            == old["agents"][agent]["adapter_sha256"]
            == EDIT_DIGESTS[agent]
        ):
            raise ValueError("The edit-trained checkpoint differs from its frozen release.")
    edit_study.frozen_fingerprints(models, directions, locator)
    return locator, models, directions, old


def locate(seed, env_type, locator):
    env = env_type()
    opening, _ = env.reset(seed, member=MEMBERS[0])
    search = membership_policy.locate(env, opening, locator)
    if not search["located"] or search["remaining"] != [search["export"]]:
        raise ValueError("The one-clue locator failed to isolate the export.")
    return search


def before_training(models, directions, locator, seeds=TEST):
    """Seal every current agent's native mixed-case trajectory before invoking either fit."""
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Use fresh mixed layouts in ascending order.")
    seals = {}
    for seed in seeds:
        search = locate(seed, factor_env.FactorEnv, locator)
        seals[seed] = {}
        for agent in AGENTS:
            rows = []
            for member in MEMBERS:
                env, initial = handoff(seed, member, search, env_type=factor_env.FactorEnv)
                run = telemetry_edit.repair(env, initial, models[agent], directions[agent])
                rows.append(
                    dict(member=member, success=run["success"], transcript_sha256=digest(run))
                )
            seals[seed][agent] = rows
    return seals


def certify(search, locator):
    return verify_tree("guided", search["initial"], locator, search)


def case_header(seed, search, proof):
    return dict(
        seed=seed,
        located=search["located"],
        export=search["export"],
        clue=search["initial"]["data"]["clue"]["signal"],
        checks=len(search["checks"]),
        bound=proof,
        agents={},
    )


def mixed_row(episode):
    row = edit_study.episode_row(episode)
    grade = episode["grade"]
    row.update(
        factor=grade["factor"],
        before_failures=grade["baseline_failures"],
    )
    return row


def control_episode(seed, member, search):
    env, initial = handoff(seed, member, search, env_type=factor_env.FactorEnv)
    episode = factor_env.reference_repair(env, initial)
    if not episode["success"] or episode["grade"]["sibling_regressions"]:
        raise ValueError(f"Public control failed native checks for layout {seed}, member {member}.")
    return {**episode, "initial": initial}


def mixed_evidence(grade):
    return dict(
        defect=grade["defect"],
        installed_factor=grade["installed_factor"],
        contract_factor=grade["expected_factor"],
        installed_operation=grade["installed_operation"],
        required_operation=grade["required_operation"],
        ambiguous_witness=grade["ambiguous_witness"],
        witness_factors=grade["witness_factors"],
    )


def failure_key(seed, agent, member, arm, domain="mixed"):
    return dict(domain=domain, seed=seed, agent=agent, member=member, arm=arm)


def evaluate_mixed(models, directions, adapters, locator, seals, repair):
    cases = []
    replay = masked_example = None
    first = dict.fromkeys(ARMS)
    for seed, expected in seals.items():
        visible = locate(seed, factor_env.FactorEnv, locator)
        masked = locate(seed, MASKED, locator)
        if (
            visible["initial"] != masked["initial"]
            or visible["checks"] != masked["checks"]
            or visible["selection"]["action"] != masked["selection"]["action"]
        ):
            raise ValueError("Masking the contract changed the public one-clue search.")
        case = case_header(seed, visible, certify(visible, locator))
        controls = {member: control_episode(seed, member, visible) for member in MEMBERS}
        case["reading"] = visible["selection"]["observation"]["data"]["fixture"]["reading"]
        case["expected"] = visible["selection"]["observation"]["data"]["expected"]
        case["control"] = [
            dict(
                member=m,
                scope=c["scope"],
                edit=c["edit"],
                factor=c["grade"]["factor"],
                checks=c["grade"]["checks"],
                success=c["success"],
                sibling_regressions=c["grade"]["sibling_regressions"],
            )
            for m, c in controls.items()
        ]
        case.update(mixed_evidence(controls[MEMBERS[0]]["grade"]))
        for agent in AGENTS:
            rows = []
            for member, seal in zip(MEMBERS, expected[agent], strict=True):
                episodes = {}
                row = dict(member=member)
                for arm in ARMS:
                    use_mask = arm == "masked"
                    env, initial = handoff(
                        seed,
                        member,
                        masked if use_mask else visible,
                        env_type=MASKED if use_mask else factor_env.FactorEnv,
                    )
                    run = (
                        telemetry_edit.repair(env, initial, models[agent], directions[agent])
                        if arm == "baseline"
                        else repair(env, initial, models[agent], directions[agent], adapters[agent])
                    )
                    row[arm] = mixed_row(run)
                    episodes[arm] = run
                    if mixed_evidence(run["grade"]) != mixed_evidence(controls[member]["grade"]):
                        raise ValueError("A matched arm changed the fault or contract.")
                    if (
                        arm == "baseline"
                        and row[arm]["transcript_sha256"] != seal["transcript_sha256"]
                    ):
                        raise ValueError("Baseline changed after training.")
                    if not run["success"] and first[arm] is None:
                        first[arm] = failure_key(seed, agent, member, arm)
                row["same_route"] = len({tuple(e["route"]) for e in episodes.values()}) == 1
                row["same_scope"] = len({e["scope"] for e in episodes.values()}) == 1
                rows.append(row)
                if masked_example is None and not episodes["masked"]["success"]:
                    masked_example = dict(
                        **failure_key(seed, agent, member, "masked"),
                        **{
                            k: case[k]
                            for k in (
                                "reading",
                                "expected",
                                "installed_factor",
                                "contract_factor",
                                "witness_factors",
                            )
                        },
                        episodes={
                            name: dict(
                                action=run["trace"][-1]["action"],
                                scope=run["scope"],
                                success=run["success"],
                                decision=run.get("mixed_decision"),
                                grade={
                                    k: run["grade"][k]
                                    for k in (
                                        "checks",
                                        "failures",
                                        "sibling_regressions",
                                        "source_after",
                                        "examples",
                                    )
                                },
                            )
                            for name, run in episodes.items()
                            if name in ("masked", "updated")
                        },
                    )
                if replay is None:
                    failure = next((a for a in ARMS if not episodes[a]["success"]), None)
                    if failure:
                        replay = dict(
                            **failure_key(seed, agent, member, failure),
                            selection="first_failure",
                            pair=case,
                            episodes=episodes,
                            control=controls[member],
                            localization=transfer_study.search_view(visible),
                        )
            case["agents"][agent] = rows
        cases.append(case)
    if replay:
        replay["masked_example"] = masked_example
    return cases, first, replay


def agent_scores(cases):
    return {
        agent: {arm: edit_study.summarize([c["agents"][agent] for c in cases], arm) for arm in ARMS}
        for agent in AGENTS
    }


def mixed_scores(cases):
    controls = [r for c in cases for r in c["control"]]
    example = next((c for c in cases if c["ambiguous_witness"]), None)
    return dict(
        layouts=len(cases),
        agents=agent_scores(cases),
        by_defect={
            defect: dict(layouts=len(rows), agents=agent_scores(rows))
            for defect in ("factor", "direction")
            if (rows := [c for c in cases if c["defect"] == defect])
        },
        ambiguous_layouts=sum(c["ambiguous_witness"] for c in cases),
        ambiguity_example={
            k: example[k]
            for k in (
                "seed",
                "reading",
                "expected",
                "installed_factor",
                "contract_factor",
                "witness_factors",
            )
        }
        if example
        else None,
        by_ambiguity={
            label: dict(layouts=len(rows), agents=agent_scores(rows))
            for label, amb in (("ambiguous", True), ("unambiguous", False))
            if (rows := [c for c in cases if c["ambiguous_witness"] == amb])
        },
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(c["checks"] for c in cases),
            exports_verified=sum(c["bound"]["exports_verified"] for c in cases),
            max_possible_checks=max(c["bound"]["max_checks"] for c in cases),
        ),
        control=dict(
            episodes=len(controls),
            verified=sum(r["success"] for r in controls),
            pairs=sum(all(r["success"] for r in c["control"]) for c in cases),
            behavioral_checks=sum(r["checks"] for r in controls),
            consumer_regressions=sum(r["sibling_regressions"] for r in controls),
        ),
    )


def legacy(models, directions, adapters, locator, old, repair):
    """Verify the old native trajectories against both this run and the released scorecard."""
    cases, scores = {}, {}
    first, replay = dict.fromkeys(("baseline", "updated")), None
    for domain, seeds in edit_study.TEST.items():
        family = []
        env_type = edit_study.ENV[domain]
        for seed, prior in zip(seeds, old["cases"][domain], strict=True):
            search = locate(seed, env_type, locator)
            case = case_header(seed, search, certify(search, locator))
            if prior["seed"] != seed or any(
                case[k] != prior[k] for k in ("export", "checks", "bound")
            ):
                raise ValueError("A released suite changed its layout, bound or locator cost.")
            for agent in AGENTS:
                rows = []
                for member, archived in zip(MEMBERS, prior["agents"][agent], strict=True):
                    env, opening = handoff(seed, member, search, env_type=env_type)
                    baseline = telemetry_edit.repair(env, opening, models[agent], directions[agent])
                    env, opening = handoff(seed, member, search, env_type=env_type)
                    updated = repair(
                        env, opening, models[agent], directions[agent], adapters[agent]
                    )
                    b = edit_study.episode_row(baseline)
                    if b != archived["updated"] or member != archived["member"]:
                        raise ValueError(
                            "The current released baseline differs from its archived episode."
                        )
                    episodes = dict(baseline=baseline, updated=updated)
                    for arm, run in episodes.items():
                        if not run["success"] and first[arm] is None:
                            first[arm] = failure_key(seed, agent, member, arm, domain)
                            if replay is None:
                                replay = dict(
                                    **first[arm],
                                    selection="first_failure",
                                    localization=transfer_study.search_view(search),
                                    pair=case,
                                    episodes=episodes,
                                )
                    rows.append(
                        dict(
                            member=member,
                            baseline=b,
                            updated=edit_study.episode_row(updated),
                            same_route=baseline["route"] == updated["route"],
                            same_scope=baseline["scope"] == updated["scope"],
                            same_grade=baseline["grade"] == updated["grade"],
                            same_trajectory=baseline == updated,
                        )
                    )
                case["agents"][agent] = rows
            family.append(case)
        cases[domain], scores[domain] = family, edit_study.family_scores(family)
    return cases, scores, first, replay


def artifacts(root):
    from . import factor_learning

    locator, models, directions, old = released(root)
    # This ordering is part of the experiment. Fitting accepts no held-out observations.
    seals = before_training(models, directions, locator)
    adapters = {n: factor_learning.fit(models[n], directions[n], locator) for n in AGENTS}
    fingerprints = {n: digest(a) for n, a in adapters.items()}
    mixed, first, replay = evaluate_mixed(
        models, directions, adapters, locator, seals, factor_learning.repair
    )
    prior_cases, prior_scores, prior_first, prior_replay = legacy(
        models, directions, adapters, locator, old, factor_learning.repair
    )
    replay = replay or prior_replay
    scores = dict(
        mixed=mixed_scores(mixed),
        legacy=prior_scores,
        first_failure={k: replay[k] for k in ("domain", "seed", "agent", "member", "arm")}
        if replay
        else None,
        first_updated_failure=first["updated"] or prior_first["updated"],
        first_masked_failure=first["masked"],
    )
    if {
        n: digest(a) for n, a in adapters.items()
    } != fingerprints or edit_study.frozen_fingerprints(
        models, directions, locator
    ) != EDIT_DIGESTS:
        raise ValueError("Evaluation changed a frozen checkpoint.")
    info = dict(
        format=FORMAT,
        generator_version=factor_env.FACTOR_VERSION,
        config=dict(
            mixed_seed_range=[TEST.start, TEST.stop - 1],
            training_seed_range=[factor_learning.TRAIN.start, factor_learning.TRAIN.stop - 1],
            legacy_seed_ranges={k: [v.start, v.stop - 1] for k, v in edit_study.TEST.items()},
            mixed_manifest_sha256=digest(list(TEST)),
            members=list(MEMBERS),
            agents=list(AGENTS),
            arms=list(ARMS),
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            replay_order=(
                "Mixed then prior telemetry then retention, ascending seed, level-eight "
                "then scale-trained, member A then B, baseline then updated then masked "
                "where applicable."
            ),
        ),
        baseline_pretraining=dict(
            episodes=len(TEST) * len(AGENTS) * len(MEMBERS), transcripts_sha256=digest(seals)
        ),
        agents={
            n: dict(
                base_checkpoint_sha256=digest(models[n]),
                edit_checkpoint_sha256=EDIT_DIGESTS[n],
                factor_checkpoint_sha256=fingerprints[n],
            )
            for n in AGENTS
        },
        locator_sha256=digest(locator),
        training={n: a["training"] for n, a in adapters.items()},
        scores=scores,
    )
    return {**info, "cases": {"mixed": mixed, **prior_cases}}, {**info, "replay": replay}, adapters


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    parser.add_argument(
        "--check", action="store_true", help="reproduce and check all artifact bytes"
    )
    parser.add_argument(
        "--baseline-only",
        action="store_true",
        help="run and fingerprint both released policies before training",
    )
    parser.add_argument("--metadata", type=Path, help="record measured runtime and artifact hashes")
    args = parser.parse_args(argv)
    if args.check and args.metadata or args.baseline_only and (args.check or args.metadata):
        parser.error("record, --check, and --baseline-only are separate operations")
    if args.baseline_only:
        locator, models, directions, _ = released(args.root)
        seals = before_training(models, directions, locator)
        print(json_line({"layouts": len(seals), "transcripts_sha256": digest(seals)}))
        return 0
    start = time.perf_counter()
    report, browser, adapters = artifacts(args.root)
    outputs = {
        "benchmarks/factor-v1.json": json_line(report) + "\n",
        "site/factor-data.js": "globalThis.PATCHWORK_FACTOR = " + json_line(browser) + ";\n",
        **{f"benchmarks/factor-checkpoints/{n}.json": json_line(a) for n, a in adapters.items()},
    }
    for filename, content in outputs.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode():
                parser.exit(1, f"Mixed factor study differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
    if args.metadata:
        metadata = dict(
            format=FORMAT,
            python=platform.python_version(),
            os=platform.system(),
            machine=platform.machine(),
            device="CPU",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256={k: hashlib.sha256(v.encode()).hexdigest() for k, v in outputs.items()},
        )
        args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")
    print(json_line(report["scores"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
