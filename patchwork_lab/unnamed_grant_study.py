"""Evaluate frozen grant repair agents on matched unnamed and named export incidents."""

import argparse
import hashlib
import json
import platform
from collections import Counter
from pathlib import Path
from time import perf_counter

from . import grant_localize, grant_repo, grant_source_study
from .grant_source_study import AGENTS, CHECKPOINTS, MEMBERS, digest, encode

ARMS = ("unnamed", "named")
TEST = range(42000, 42064)
GROUP_BUDGET = 10
REPAIR_BUDGET = 24
REPORT = Path("benchmarks/unnamed-grant-v1.json")
REPLAY = Path("benchmarks/unnamed-grant-replay.json")
METADATA = Path("benchmarks/unnamed-grant-run.json")
BROWSER = Path("site/unnamed-grant-data.js")
# SHA-256 of the exact files published in Patchwork Lab commit 2e7a1e8.
HASHES = {
    "frozen": "b68f1bb1fbdf880100ee8e5403ee6174ce4fc6642b9603b01998180c7268eb81",
    "fresh": "6368b5a987de0eae4696c4a00f9e828e0776d72e97d4695669f61871e9abfe91",
}


def load_models(root):
    models = {}
    for agent, expected in HASHES.items():
        raw = (root / CHECKPOINTS / f"{agent}.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"{agent} source checkpoint differs from the published release")
        models[agent] = json.loads(raw)
    return models


def evaluate(models, seed, member):
    runs = {
        agent: {arm: grant_localize.rollout(models[agent], seed, member, arm) for arm in ARMS}
        for agent in AGENTS
    }
    # Only the evaluator inspects the fault location. The agents have already finished.
    case = grant_repo.generate(seed, member, split="test")
    for agent in AGENTS:
        for arm, ep in runs[agent].items():
            validate_episode(ep, case, seed, member, arm, GROUP_BUDGET)
    return case, runs


def validate_episode(ep, case, seed, member, arm, group_budget):
    if ep["seed"] != seed or ep["member"] != member or ep["hint"] is not None:
        raise ValueError("unmatched incident or unexpected file hint")
    if ep["topology"] != case.topology or ep["fault_kind"] != case.fault_kind:
        raise ValueError("the incident changed across evaluation arms")
    if arm != "named" and case.reported_route in ep["report"]:
        raise ValueError("the unnamed report reveals the faulty export")
    if arm == "named" and (ep["report"] != case.report or ep["group_checks"]):
        raise ValueError("the named control must receive the original report directly")
    if ep["located"] != (ep["selected_route"] == case.reported_route):
        raise ValueError("endpoint score disagrees with the generated fault")
    if ep["correct_layer"] != (ep["path"] == case.fault_path):
        raise ValueError("source diagnosis disagrees with the patch destination")
    if ep["group_checks"] != len(ep["group_steps"]) or ep["group_checks"] > group_budget:
        raise ValueError("group budget mismatch")
    if ep["endpoint_executions"] != sum(s["checked"] for s in ep["group_steps"]):
        raise ValueError("endpoint execution count differs from group trace")
    if not 0 <= ep["actions"] <= REPAIR_BUDGET:
        raise ValueError("source repair exceeded its action budget")
    if ep["success"] != (ep["located"] and ep["grade"]["passed"]):
        raise ValueError("terminal success disagrees with localization and code grade")
    if ep["success"] and not ep["patch"]:
        raise ValueError("a successful repair must change the generated source")


def outcome(ep):
    record = grant_source_study.outcome(ep)
    for field in (
        "located",
        "correct_layer",
        "group_checks",
        "endpoint_executions",
        "failure_stage",
    ):
        record[field] = ep[field]
    record["selected_route"] = ep["selected_route"]
    record["targeted_file"] = ep["path"]
    record["patched_file"] = ep["path"] if ep["patch"] else None
    return record


def arm_score(rows, agent, arm):
    stat = grant_source_study.aggregate(rows, agent, arm)
    episodes = [m["agents"][agent][arm] for row in rows for m in row["members"].values()]
    group_checks = [ep["group_checks"] for ep in episodes]
    stat.update(
        located=sum(ep["located"] for ep in episodes),
        correct_layer=sum(ep["correct_layer"] for ep in episodes),
        group_checks=sum(group_checks),
        mean_group_checks=sum(group_checks) / len(episodes),
        max_group_checks=max(group_checks),
        group_check_distribution=dict(sorted(Counter(map(str, group_checks)).items())),
        endpoint_executions=sum(ep["endpoint_executions"] for ep in episodes),
        failure_stages=dict(Counter(ep["failure_stage"] for ep in episodes if not ep["success"])),
    )
    return stat


def summarize(rows):
    agents = {}
    for agent in AGENTS:
        methods = {}
        paired = dict.fromkeys(("both", "named_only", "unnamed_only", "neither"), 0)
        for row in rows:
            unnamed, named = (
                all(m["agents"][agent][arm]["success"] for m in row["members"].values())
                for arm in ARMS
            )
            label = {
                (True, True): "both",
                (False, True): "named_only",
                (True, False): "unnamed_only",
                (False, False): "neither",
            }[unnamed, named]
            paired[label] += 1
        for arm in ARMS:
            methods[arm] = arm_score(rows, agent, arm)
        methods["paired"] = paired
        agents[agent] = methods
    return {
        "pairs": len(rows),
        "endpoints": grant_repo.ENDPOINTS,
        "group_budget": GROUP_BUDGET,
        "repair_budget": REPAIR_BUDGET,
        "agents": agents,
    }


def compare(models, seeds):
    seeds = list(seeds)
    if not seeds or seeds != sorted(set(seeds)) or min(seeds) < TEST.start:
        raise ValueError("supply unique ascending fresh seeds starting at 42000 or later")
    rows = []
    replay = None
    for seed in seeds:
        row = {"seed": seed, "members": {}}
        for member in MEMBERS:
            case, runs = evaluate(models, seed, member)
            row["members"][member] = {
                "route": case.reported_route,
                "fault_kind": case.fault_kind,
                "fault_path": case.fault_path,
                "topology": case.topology,
                "agents": {
                    a: {arm: outcome(ep) for arm, ep in arms.items()} for a, arms in runs.items()
                },
            }
            for agent in AGENTS:
                for arm in ARMS:
                    success = runs[agent][arm]["success"]
                    if replay is None or (not success and replay["reason"] == "first_success"):
                        replay = {
                            "reason": "first_success" if success else "first_failure",
                            "seed": seed,
                            "member": member,
                            "agent": agent,
                            "arm": arm,
                            "episodes": runs,
                            "fault_kind": case.fault_kind,
                            "topology": case.topology,
                        }
        first, second = row["members"].values()
        if (
            first["route"] != second["route"]
            or first["topology"] != second["topology"]
            or {first["fault_kind"], second["fault_kind"]} != {"loader", "exporter"}
        ):
            raise ValueError("the two grant cases are not a matched layout")
        rows.append(row)
    return {"cases": rows, "summary": summarize(rows)}, replay


def build(root):
    models = load_models(root)
    frozen = encode(models)
    report, replay = compare(models, TEST)
    if encode(models) != frozen:
        raise ValueError("a checkpoint changed during evaluation")
    report["design"] = {
        "study": "unnamed-grant-v1",
        "checkpoint_release": "2e7a1e813782f8afc3de21df79159a48f5d39133",
        "checkpoint_file_sha256": HASHES,
        "test_seeds": list(TEST),
        "device": "CPU",
        "selection_order": ["seed ascending", list(MEMBERS), list(AGENTS), list(ARMS)],
        "replay_sha256": digest(encode(replay)),
        "file_hint": False,
        "locator": "fixed balanced halving of the sorted public endpoint inventory",
    }
    browser = {"summary": report["summary"], "replay": replay}
    files = {
        REPORT: encode(report) + "\n",
        REPLAY: encode(replay) + "\n",
        BROWSER: "window.UNNAMED_GRANT_STUDY = " + encode(browser) + ";\n",
    }
    return report["summary"], files


def add_commands(parser):
    commands = parser.add_subparsers(dest="unnamed_command", required=True)
    study = commands.add_parser("study", help="run the paired named and unnamed evaluation")
    mode = study.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write measured study artifacts")
    mode.add_argument("--check", action="store_true", help="check results against a fresh run")
    episode = commands.add_parser("episode", help="run an individual agent and print its trace")
    episode.add_argument("--seed", type=int, default=TEST.start)
    episode.add_argument("--member", choices=MEMBERS, default=MEMBERS[0])
    episode.add_argument("--agent", choices=AGENTS, default=AGENTS[0])
    episode.add_argument("--arm", choices=ARMS, default=ARMS[0])
    for command in (study, episode):
        command.add_argument("--root", type=Path, default=Path.cwd(), help="Patchwork Lab checkout")


def execute(args):
    if args.unnamed_command == "episode":
        model = load_models(args.root)[args.agent]
        ep = grant_localize.rollout(model, args.seed, args.member, args.arm)
        print(json.dumps(ep, indent=2))
        return int(not ep["success"])
    start = perf_counter()
    summary, files = build(args.root)
    verify_or_write(args.root, files, METADATA, check=args.check, elapsed=perf_counter() - start)
    print(json.dumps(summary, indent=2))
    return 0


def verify_or_write(root, files, metadata_path, *, check, elapsed):
    hashes = {str(path): digest(s) for path, s in files.items()}
    if check:
        for path, content in files.items():
            if (root / path).read_bytes() != content.encode():
                raise ValueError(f"reproduction differs for {path}")
        if json.loads((root / metadata_path).read_bytes())["sha256"] != hashes:
            raise ValueError("recorded artifact digests differ")
    else:
        for path, s in files.items():
            (root / path).write_bytes(s.encode())
        metadata = {
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            "device": "CPU",
            "elapsed_seconds": round(elapsed, 3),
            "sha256": hashes,
        }
        (root / metadata_path).write_text(json.dumps(metadata, indent=2) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_commands(parser)
    try:
        return execute(parser.parse_args(argv))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
