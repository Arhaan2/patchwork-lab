"""Compare native frozen and edit-trained repair agents on telemetry and retention."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

from . import membership_policy, telemetry_edit, transfer_study
from .budget_study import LOCATOR_DIGEST
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .group_choice_env import GROUP_CHOICE_VERSION, GroupChoiceEnv
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff
from .membership_study import verify_tree
from .scale_study import AGENTS, digest
from .telemetry_env import TELEMETRY_VERSION, TelemetryEnv

FORMAT = "patchwork-telemetry-edit-study-v1"
ARMS = ("baseline", "updated")
TEST = {"telemetry": range(21000, 21064), "retention": range(22000, 22064)}
ENV = {"telemetry": TelemetryEnv, "retention": GroupChoiceEnv}


def episode_row(episode):
    grade = episode["grade"]
    return dict(
        success=episode["success"],
        submitted=episode["submitted"],
        scope=episode["scope"],
        edit=episode["edit"],
        failure_stage=episode["failure_stage"],
        policy_key=episode["policy_key"],
        route_complete=grade["evidence_complete"],
        checks=grade["checks"],
        failures=grade["failures"],
        sibling_regressions=grade["sibling_regressions"],
        transcript_sha256=digest(episode),
    )


def matched_member(seed, member, search, env_type, model, adapter):
    env, opening = handoff(seed, member, search, env_type=env_type)
    baseline = transfer_study.frozen_repair(env, opening, model)
    env, opening = handoff(seed, member, search, env_type=env_type)
    updated = telemetry_edit.repair(env, opening, model, adapter)
    episodes = {"baseline": baseline, "updated": updated}
    row = dict(
        member=member,
        baseline=episode_row(baseline),
        updated=episode_row(updated),
        same_trajectory=baseline == updated,
        same_grade=baseline["grade"] == updated["grade"],
        same_route=baseline["route"] == updated["route"],
        same_scope=baseline["scope"] == updated["scope"],
    )
    return episodes, row


def summarize(pairs, arm):
    rows = [member[arm] for pair in pairs for member in pair]
    return dict(
        episodes=len(rows),
        pairs=sum(all(member[arm]["success"] for member in pair) for pair in pairs),
        verified=sum(r["success"] for r in rows),
        submitted=sum(r["submitted"] for r in rows),
        route_complete=sum(r["route_complete"] for r in rows),
        consumer_regressions=sum(r["sibling_regressions"] for r in rows),
        behavioral_checks=sum(r["checks"] for r in rows),
        behavioral_failures=sum(r["failures"] for r in rows),
        failure_stages=dict(Counter(r["failure_stage"] for r in rows if not r["success"])),
    )


def family_scores(cases):
    agents = {}
    for name in AGENTS:
        pairs = [case["agents"][name] for case in cases]
        rows = [row for pair in pairs for row in pair]
        agents[name] = {
            **{arm: summarize(pairs, arm) for arm in ARMS},
            "matched_trajectories": sum(r["same_trajectory"] for r in rows),
            "matched_grades": sum(r["same_grade"] for r in rows),
            "matched_routes": sum(r["same_route"] for r in rows),
            "matched_scopes": sum(r["same_scope"] for r in rows),
            "newly_repaired": sum(
                r["updated"]["success"] and not r["baseline"]["success"] for r in rows
            ),
            "lost_repairs": sum(
                r["baseline"]["success"] and not r["updated"]["success"] for r in rows
            ),
        }
    return dict(
        layouts=len(cases),
        agents=agents,
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(c["checks"] for c in cases),
            max_checks=max(c["checks"] for c in cases),
            exports_verified=sum(c["bound"]["exports_verified"] for c in cases),
            max_possible_checks=max(c["bound"]["max_checks"] for c in cases),
        ),
    )


def compare(models, adapters, locator, splits=TEST):
    if set(splits) != set(TEST):
        raise ValueError("Provide a fresh layout split for each codebase.")
    cases, domains = {}, {}
    replay = first_updated_failure = None
    for domain, authorized in TEST.items():
        seeds = tuple(splits[domain])
        if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(authorized):
            raise ValueError(f"Use distinct ascending fresh {domain} layouts.")
        env_type = ENV[domain]
        family = []
        for seed in seeds:
            env = env_type()
            opening, _ = env.reset(seed, member=MEMBERS[0])
            search = membership_policy.locate(env, opening, locator)
            proof = verify_tree("guided", opening, locator, search)
            if not search["located"] or search["remaining"] != [search["export"]]:
                raise ValueError("The frozen locator did not identify the failing export.")
            case = dict(
                domain=domain,
                seed=seed,
                located=search["located"],
                export=search["export"],
                clue=opening["data"]["clue"]["signal"],
                checks=len(search["checks"]),
                bound=proof,
                agents={},
            )
            for agent in AGENTS:
                rows = []
                for member in MEMBERS:
                    episodes, row = matched_member(
                        seed, member, search, env_type, models[agent], adapters[agent]
                    )
                    rows.append(row)
                    for arm in ARMS:
                        if episodes[arm]["success"]:
                            continue
                        key = dict(domain=domain, seed=seed, agent=agent, member=member, arm=arm)
                        if arm == "updated" and first_updated_failure is None:
                            first_updated_failure = key
                        if replay is None:
                            replay = dict(
                                **key,
                                selection="first_failure",
                                localization=transfer_study.search_view(search),
                                episodes=episodes,
                                pair=case,
                            )
                case["agents"][agent] = rows
            family.append(case)
        cases[domain] = family
        domains[domain] = family_scores(family)
    scores = dict(
        domains=domains,
        first_failure={k: replay[k] for k in ("domain", "seed", "agent", "member", "arm")}
        if replay
        else None,
        first_updated_failure=first_updated_failure,
    )
    return scores, cases, replay


def frozen_fingerprints(models, adapters, locator):
    if digest(locator) != LOCATOR_DIGEST:
        raise ValueError("The one-clue locator changed.")
    seals = {}
    for name in AGENTS:
        base = digest(models[name])
        if (
            base != transfer_study.CHECKPOINTS[name]
            or adapters[name]["base_checkpoint_sha256"] != base
        ):
            raise ValueError("A repair adapter must extend its original unmodified checkpoint.")
        seals[name] = digest(adapters[name])
    return seals


def artifacts(root):
    locator, models, originals = transfer_study.frozen_inputs(root)
    adapters = {agent: telemetry_edit.fit(models[agent], locator) for agent in AGENTS}
    seals = frozen_fingerprints(models, adapters, locator)
    scores, cases, replay = compare(models, adapters, locator)
    if frozen_fingerprints(models, adapters, locator) != seals:
        raise ValueError("An adapter changed during held-out evaluation.")
    info = dict(
        format=FORMAT,
        generators=dict(telemetry=TELEMETRY_VERSION, retention=GROUP_CHOICE_VERSION),
        config=dict(
            training_seed_range=[telemetry_edit.TRAIN.start, telemetry_edit.TRAIN.stop - 1],
            **{f"{k}_seed_range": [v.start, v.stop - 1] for k, v in TEST.items()},
            test_seed_sha256={k: digest(list(v)) for k, v in TEST.items()},
            members=list(MEMBERS),
            agents=list(AGENTS),
            arms=list(ARMS),
            exports_per_layout=EXPORTS,
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            replay_order=(
                "Telemetry then retention, ascending seed, level-eight then scale-trained, "
                "member A then B, baseline then updated."
            ),
        ),
        agents={a: {**originals[a], "adapter_sha256": seals[a]} for a in AGENTS},
        locator={**locator, "checkpoint_sha256": LOCATOR_DIGEST},
        training={a: adapters[a]["training"] for a in AGENTS},
        scores=scores,
    )
    return {**info, "cases": cases}, {**info, "replay": replay}, adapters


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    parser.add_argument(
        "--check", action="store_true", help="reproduce training, scores and replay"
    )
    parser.add_argument("--metadata", type=Path, help="record runtime and artifact fingerprints")
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a run")
    start = time.perf_counter()
    report, browser, adapters = artifacts(args.root)
    outputs = {
        "benchmarks/edit-v1.json": json_line(report) + "\n",
        "site/edit-data.js": "globalThis.PATCHWORK_EDIT = " + json_line(browser) + ";\n",
        **{
            f"benchmarks/edit-checkpoints/{name}.json": json_line(adapter)
            for name, adapter in adapters.items()
        },
    }
    for filename, content in outputs.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode():
                parser.exit(1, f"Edit study artifact differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
    if args.metadata:
        args.metadata.write_text(
            json.dumps(
                dict(
                    format=FORMAT,
                    python=platform.python_version(),
                    os=platform.system(),
                    machine=platform.machine(),
                    device="CPU",
                    elapsed_seconds=round(time.perf_counter() - start, 3),
                    artifact_sha256={
                        k: hashlib.sha256(v.encode()).hexdigest() for k, v in outputs.items()
                    },
                ),
                indent=2,
            )
            + "\n"
        )
    print(json_line(report["scores"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
