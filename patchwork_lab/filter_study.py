"""Compare two learned filter writers against the released tenant-only edit on matched grants."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from pathlib import Path

from . import filter_learning, tenant_policy, tenant_study
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .filter_env import FILTER_VERSION, FilterEnv
from .governing_scale_study import _native_failure, _RecordedActions
from .governing_study import artifact_file
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import handoff, transition
from .scale_study import AGENTS, digest
from .transfer_study import frozen_inputs

TEST = range(39000, 39064)
ARMS = ("supplied", "written")
FORMAT = "patchwork-filter-writing-pilot-v1"
REPORT = "benchmarks/filter-writing-v1.json"
REPLAY = "benchmarks/filter-writing-replay.json"
BROWSER = "site/filter-writing-data.js"
CHECKPOINT_DIR = "benchmarks/filter-writing-checkpoints"
TARGET_COUNTS = (
    "own_total",
    "own_kept",
    "partner_granted",
    "partner_kept",
    "partner_ungranted",
    "partner_excluded",
    "unrelated_total",
    "unrelated_excluded",
)


def _seeds(seeds):
    seeds = tuple(seeds)
    if not seeds or seeds != tuple(sorted(set(seeds))) or not set(seeds).issubset(TEST):
        raise ValueError("Use distinct ascending held-out seeds between 39000 and 39063.")
    return seeds


def _locations(seed, locator):
    runs = {m: tenant_study._locate(seed, locator, env_type=FilterEnv, member=m) for m in MEMBERS}
    opening, steps, _, miss = runs["a"]
    if len(opening["data"]["exports"]) != EXPORTS:
        raise ValueError("Unexpected export count.")
    selections = {}
    checks = [s for s in steps if s["action"]["type"] == "check_group"]
    if len(checks) > GROUP_BUDGET:
        raise ValueError("The locator exceeded its budget.")
    for m, (initial, location, _, reason) in runs.items():
        selected = location[len(checks) :]
        if initial != opening or location[: len(checks)] != checks or reason != miss:
            raise ValueError("Pair members did not reproduce the same search.")
        if len(selected) > 1 or (selected and selected[0]["action"]["type"] != "select_export"):
            raise ValueError("Unexpected localization action sequence.")
        selections[m] = selected[0] if selected else None
    if (selections["a"] or {}).get("action") != (selections["b"] or {}).get("action"):
        raise ValueError("The members opened different exports.")
    return opening, checks, selections, {m: run[2] for m, run in runs.items()}, miss


def _run(seed, member, search, model, writer=None):
    env, initial = handoff(seed, member, search, env_type=FilterEnv)
    rec = _RecordedActions(env)
    try:
        if writer is None:
            tenant_policy.repair(rec, initial, model)
        else:
            filter_learning.repair(rec, initial, model, writer)
    except ValueError:
        if not _native_failure(rec.steps):
            raise
    return rec.steps


def before_training(locator, models, seeds=TEST):
    """Keep only fingerprints of supplied runs. Fitting receives no evaluation observations."""
    seals = {}
    for seed in _seeds(seeds):
        opening, checks, selections, paths, miss = _locations(seed, locator)
        seals[seed] = dict(
            location=digest([opening, checks, selections]),
            agents={
                a: {m: digest([] if miss else _run(seed, m, paths[m], models[a])) for m in MEMBERS}
                for a in AGENTS
            },
        )
    return seals


def _target_counts(grade):
    counts = dict.fromkeys(TARGET_COUNTS, 0)
    for check in grade["verifications"] if grade else ():
        if check["consumer"] != "target":
            continue
        expected, returned = set(check["expected"]), set(check["after"])
        granted = check["partner"] in check["grants"]
        if granted != grade["target_partner_granted"] or check["partner"] == check["tenant"]:
            raise ValueError("The target grant or partner identity is inconsistent.")
        for record in check["records"]:
            owner, identifier = record["tenant"], record["id"]
            kept = identifier in returned
            if owner == check["tenant"]:
                total, result, correct = "own_total", "own_kept", kept
            elif owner == check["partner"] and granted:
                total, result, correct = "partner_granted", "partner_kept", kept
            elif owner == check["partner"]:
                total, result, correct = "partner_ungranted", "partner_excluded", not kept
            else:
                total, result, correct = "unrelated_total", "unrelated_excluded", not kept
            authorized = owner == check["tenant"] or (owner == check["partner"] and granted)
            if (identifier in expected) != authorized:
                raise ValueError("An independently issued record disagrees with the target grant.")
            counts[total] += 1
            counts[result] += int(correct)
    return counts


def _outcome(steps, arm):
    row = tenant_study._outcome(steps)
    grade = steps[-1]["observation"]["data"] if row["graded"] else None
    action = steps[-1]["action"] if row["submitted"] else {}
    if action:
        written = action.get("edit") == "source" and isinstance(action.get("source"), str)
        supplied = action.get("edit") == "tenant_only" and "source" not in action
        if not (written if arm == "written" else supplied):
            raise ValueError("Repair submission does not match the comparison arm.")
        if written and grade and grade["source_after"] != action["source"]:
            raise ValueError("The grade differs from the submitted filter.")
    return dict(
        **row,
        target=_target_counts(grade),
        target_partner_granted=grade["target_partner_granted"] if grade else None,
        invalid_source=bool(grade and grade.get("source_valid") is False),
        source_sha256=hashlib.sha256(action["source"].encode()).hexdigest()
        if "source" in action
        else None,
    )


def _failure(miss, agents):
    if miss:
        return dict(phase="localization", agent=None, member=None, arm=None, reason=miss)
    for a in AGENTS:
        for m in MEMBERS:
            for arm in ARMS:
                ep = agents[a][m][arm]
                if not ep["passed"]:
                    row = _outcome(ep["steps"], arm)
                    target = row["target"]
                    if row["invalid_source"]:
                        reason = ep["grade"]["source_error"]
                    elif target["partner_kept"] < target["partner_granted"]:
                        reason = "The patched target dropped authorized partner records."
                    elif target["partner_excluded"] < target["partner_ungranted"]:
                        reason = "The patched target returned partner records without a grant."
                    else:
                        reason = tenant_study._reason(row, ep["steps"])
                    return dict(phase="repair", agent=a, member=m, arm=arm, reason=reason)
    return None


def _witness(agents):
    """Choose one partner ID shared by both native target fixtures at their grant split."""
    targets = {}
    for member in MEMBERS:
        grades = (agents[a][member][arm]["grade"] for a in AGENTS for arm in ARMS)
        grade = next((g for g in grades if g), None)
        if not grade:
            return None
        targets[member] = {
            r["batch"]: r for r in grade["verifications"] if r["consumer"] == "target"
        }
    if targets["a"].keys() != targets["b"].keys():
        raise ValueError("The target fixtures cover different batches.")
    witness = None
    for batch, first in targets["a"].items():
        second = targets["b"][batch]
        if any(
            first[k] != second[k] for k in ("records", "tenant", "partner", "before", "component")
        ):
            raise ValueError("The partner comparison changed the target fixture.")
        granted = [m for m in MEMBERS if first["partner"] in targets[m][batch]["grants"]]
        if len(granted) != 1:
            raise ValueError("The target fixture requires opposite partner grants.")
        for record in first["records"]:
            if witness is None and record["tenant"] == first["partner"]:
                witness = dict(
                    batch=batch,
                    record=record["id"],
                    partner=record["tenant"],
                    granted_member=granted[0],
                    ungranted_member="b" if granted[0] == "a" else "a",
                )
    if witness is None:
        raise ValueError("Both graded members need a common partner record.")
    return witness


def _selection(miss, agents):
    failure = _failure(miss, agents)
    return dict(
        selection="first_failure" if failure else "first_success",
        **(
            failure
            or dict(
                phase="repair",
                agent=AGENTS[0],
                member=MEMBERS[0],
                arm="written",
                reason="Both filters repaired both members for each agent.",
            )
        ),
    )


def verify_replay(replay):
    agents = replay["agents"]
    if set(agents) != set(AGENTS) or set(replay["selections"]) != set(MEMBERS):
        raise ValueError("Replay must contain both agents and both members.")
    for a in AGENTS:
        if set(agents[a]) != set(MEMBERS):
            raise ValueError("Incomplete replay pair.")
        for m in MEMBERS:
            if set(agents[a][m]) != set(ARMS):
                raise ValueError("Replay needs both filters.")
            location = list(replay["localization"])
            if selected := replay["selections"][m]:
                location.append(selected)
            miss = tenant_study._location_failure(replay["initial"], location)
            for arm, ep in agents[a][m].items():
                env = FilterEnv()
                opening, _ = env.reset(replay["seed"], member=m)
                if opening != replay["initial"]:
                    raise ValueError("The native opening differs from the stored replay.")
                for record in (*location, *ep["steps"]):
                    if transition(env, record["action"]) != record:
                        raise ValueError("A recorded action differs from the native replay.")
                if ep != tenant_study._episode(ep["steps"], _outcome(ep["steps"], arm)):
                    raise ValueError("The filter replay verdict or grade differs.")
    if any(replay[k] != v for k, v in _selection(miss, agents).items()):
        raise ValueError("The replay selection differs from the recorded outcomes.")
    if replay["witness"] != _witness(agents):
        raise ValueError("The selected partner record differs from the native fixtures.")


def _matched(episodes):
    supplied, written = (episodes[a] for a in ARMS)
    inspections = [
        [s for s in ep["steps"] if s["action"]["type"] == "inspect"] for ep in (supplied, written)
    ]
    if inspections[0] != inspections[1]:
        raise ValueError("Written and supplied filters followed different inspections.")
    if not supplied["grade"] or not written["grade"]:
        return
    for key in ("component", "citation", "evidence"):
        if supplied["steps"][-1]["action"][key] != written["steps"][-1]["action"][key]:
            raise ValueError("The written and supplied bindings, evidence or citations differ.")

    def fixture(ep):
        return [
            {k: v for k, v in check.items() if k not in {"after", "policy_after"}}
            for check in ep["grade"]["verifications"]
        ]

    if fixture(supplied) != fixture(written):
        raise ValueError("Filters received different record manifests.")


def compare(locator, models, writers, seals, seeds=TEST):
    cases, first, featured = [], None, None
    for seed in _seeds(seeds):
        opening, checks, selections, paths, miss = _locations(seed, locator)
        if digest([opening, checks, selections]) != seals[seed]["location"]:
            raise ValueError("Held-out search changed after fitting.")
        case = dict(
            seed=seed,
            checks=len(checks),
            located=miss is None,
            locator_trace_sha256=digest(checks),
            export=selections["a"]["action"]["component"] if selections["a"] else None,
            agents={},
        )
        episodes = {}
        for a in AGENTS:
            episodes[a], case["agents"][a] = {}, {}
            for m in MEMBERS:
                pair, results = {}, {}
                for arm in ARMS:
                    writer = writers[a] if arm == "written" else None
                    steps = [] if miss else _run(seed, m, paths[m], models[a], writer)
                    results[arm] = _outcome(steps, arm)
                    pair[arm] = tenant_study._episode(steps, results[arm])
                if results["supplied"]["transcript_sha256"] != seals[seed]["agents"][a][m]:
                    raise ValueError(
                        "The frozen supplied filter differed from its pretraining run."
                    )
                _matched(pair)
                episodes[a][m], case["agents"][a][m] = pair, results
        witness = _witness(episodes)
        selection = _selection(miss, episodes)
        failure = selection["selection"] == "first_failure"
        if featured is None or (first is None and failure):
            featured = dict(
                seed=seed,
                **selection,
                initial=opening,
                localization=checks,
                selections=selections,
                agents=episodes,
                witness=witness,
            )
            if failure:
                first = {
                    k: featured[k] for k in ("seed", "phase", "agent", "member", "arm", "reason")
                }
        cases.append(case)
    verify_replay(featured)
    featured["replayed"] = True
    return _summary(cases, first), cases, featured


def _summary(cases, first):
    agents = {a: {} for a in AGENTS}
    for arm in ARMS:
        cohort = [
            {**c, "agents": {a: {m: c["agents"][a][m][arm] for m in MEMBERS} for a in AGENTS}}
            for c in cases
        ]
        totals = tenant_study._scores(cohort, first)
        for a in AGENTS:
            rows = [c["agents"][a][m] for c in cohort for m in MEMBERS]
            agents[a][arm] = dict(
                **totals["agents"][a],
                target={k: sum(r["target"][k] for r in rows) for k in TARGET_COUNTS},
                invalid_sources=sum(r["invalid_source"] for r in rows),
                by_grant={
                    label: dict(
                        episodes=sum(r["target_partner_granted"] is grant for r in rows),
                        verified=sum(
                            r["target_partner_granted"] is grant and r["success"] for r in rows
                        ),
                    )
                    for label, grant in (("granted", True), ("ungranted", False))
                },
            )
    paired = {}
    labels = {
        (True, True): "both",
        (True, False): "supplied_only",
        (False, True): "written_only",
        (False, False): "neither",
    }
    for a in AGENTS:
        categories = Counter(
            labels[tuple(all(c["agents"][a][m][arm]["success"] for m in MEMBERS) for arm in ARMS)]
            for c in cases
        )
        paired[a] = {label: categories[label] for label in labels.values()}
    return dict(
        layouts=len(cases),
        locator=totals["locator"],
        agents=agents,
        paired_repairs=paired,
        first_failure=first,
    )


def run(root, check=False):
    locator, models, _ = frozen_inputs(root)
    parents = digest([locator, models])
    seals = before_training(locator, models)
    writers = {a: filter_learning.fit(models[a], locator) for a in AGENTS}
    hashes = {a: digest(w) for a, w in writers.items()}
    scores, cases, replay = compare(locator, models, writers, seals)
    if digest([locator, models]) != parents or {a: digest(w) for a, w in writers.items()} != hashes:
        raise ValueError("Evaluation changed a released or fitted checkpoint.")
    common = dict(
        format=FORMAT,
        generator_version=FILTER_VERSION,
        scores=scores,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            training_seed_range=[filter_learning.TRAIN.start, filter_learning.TRAIN.stop - 1],
            test_manifest_sha256=digest(list(TEST)),
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            exports_per_layout=EXPORTS,
            agents=list(AGENTS),
            members=list(MEMBERS),
            arms=list(ARMS),
            failure_order=(
                "Ascending seed, location, level-eight then scale-trained, "
                "A then B, supplied then written."
            ),
        ),
        baseline_pretraining=dict(
            episodes=len(TEST) * len(MEMBERS) * len(AGENTS), transcripts_sha256=digest(seals)
        ),
        checkpoints=dict(
            locator_sha256=digest(locator),
            parents={a: digest(models[a]) for a in AGENTS},
            writers=hashes,
        ),
        training={a: w["training"] for a, w in writers.items()},
    )
    outputs = {
        REPORT: json_line({**common, "cases": cases, "replay_sha256": digest(replay)}) + "\n",
        REPLAY: json_line(replay) + "\n",
        BROWSER: "globalThis.PATCHWORK_FILTER_WRITING = "
        + json_line({**common, "replay": replay})
        + ";\n",
        **{f"{CHECKPOINT_DIR}/{a}.json": json_line(w) for a, w in writers.items()},
    }
    return scores, {p: artifact_file(root, p, data, check) for p, data in outputs.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="reproduce canonical study artifacts")
    mode.add_argument("--replay", action="store_true", help="rerun the featured paired filters")
    mode.add_argument(
        "--metadata", type=Path, help="capture elapsed CPU-study time and artifact hashes"
    )
    args = parser.parse_args(argv)
    if args.replay:
        replay = json.loads((args.root / REPLAY).read_bytes())
        verify_replay(replay)
        print(f"{replay['selection']}  seed {replay['seed']}  {replay['reason']}")
        if witness := replay["witness"]:
            print(
                f"Target witness {witness['record']} owned by {witness['partner']} "
                f"in {witness['batch']}"
            )
            for a in AGENTS:
                for m in MEMBERS:
                    for arm, episode in replay["agents"][a][m].items():
                        grade = episode["grade"]
                        if grade is None:
                            print(f"{a}/{m}/{arm}  no graded submission")
                            continue
                        row = next(
                            r
                            for r in grade["verifications"]
                            if r["consumer"] == "target" and r["batch"] == witness["batch"]
                        )
                        print(
                            f"{a}/{m}/{arm}  grant={witness['partner'] in row['grants']}  "
                            f"returned={witness['record'] in row['after']}  "
                            f"passed={episode['passed']}"
                        )
                        if arm == "written":
                            print(grade["source_after"].rstrip())
        return 0
    start = time.perf_counter()
    scores, hashes = run(args.root, args.check)
    if args.metadata:
        metadata = dict(
            format=FORMAT,
            python=platform.python_version(),
            os=platform.system(),
            machine=platform.machine(),
            device="CPU",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256=hashes,
        )
        args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")
    print(json_line(scores))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
