"""Train and compare source-repair policies on the same generated grant incidents."""

import argparse
import hashlib
import json
import platform
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

from . import grant_policy, grant_repo

AGENTS = ("frozen", "fresh")
ARMS = ("blind", "hinted")
MEMBERS = ("a", "b")
TRAIN = range(40000, 40064)
TEST = range(41000, 41064)
BUDGET = 24
REPORT = Path("benchmarks/grant-source-v1.json")
REPLAY = Path("benchmarks/grant-source-replay.json")
METADATA = Path("benchmarks/grant-source-run.json")
BROWSER = Path("site/grant-source-data.js")
CHECKPOINTS = Path("benchmarks/grant-source-checkpoints")


def encode(data):
    return json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def outcome(episode):
    grade = episode["grade"]
    return {
        "success": episode["success"],
        "actions": episode["actions"],
        "regressions": grade["regressions"],
        "target_passed": grade["target_passed"],
        "source_reads": sum(step["action"] == "read" for step in episode["steps"]),
        "checks": {k: dict(v) for k, v in grade["checks"].items()},
    }


def run_member(models, seed, member):
    runs = {
        agent: {
            arm: grant_policy.rollout(models[agent], seed, member, file_hint=(arm == "hinted"))
            for arm in ARMS
        }
        for agent in AGENTS
    }
    case = grant_repo.generate(seed, member, split="test")
    for agent in AGENTS:
        for arm in ARMS:
            ep = runs[agent][arm]
            expected_hint = case.fault_path if arm == "hinted" else None
            if ep["report"] != case.report or ep["hint"] != expected_hint:
                raise ValueError("incident or hint changed across matched runs")
            if ep["actions"] > BUDGET or bool(ep["grade"]["passed"]) != ep["success"]:
                raise ValueError("inconsistent episode grade or budget")
    return case, runs


def aggregate(rows, agent, arm):
    episodes = [m["agents"][agent][arm] for row in rows for m in row["members"].values()]
    count = len(episodes)
    sums = Counter()
    totals = Counter()
    for episode in episodes:
        for category, check in episode["checks"].items():
            sums[category] += check["passed"]
            totals[category] += check["total"]
    return {
        "pairs": sum(
            all(m["agents"][agent][arm]["success"] for m in row["members"].values()) for row in rows
        ),
        "episodes": sum(e["success"] for e in episodes),
        "regressions": sum(e["regressions"] for e in episodes),
        "mean_actions": sum(e["actions"] for e in episodes) / count,
        "mean_reads": sum(e["source_reads"] for e in episodes) / count,
        "checks": {k: {"passed": sums[k], "total": totals[k]} for k in totals},
        "by_fault": {
            kind: sum(
                m["agents"][agent][arm]["success"]
                for row in rows
                for m in row["members"].values()
                if m["fault_kind"] == kind
            )
            for kind in ("loader", "exporter")
        },
    }


def compare(models, seeds):
    seeds = list(seeds)
    if not seeds or seeds != sorted(set(seeds)) or not set(seeds).isdisjoint(TRAIN):
        raise ValueError("supply unique ascending held-out seeds")
    records = []
    first_success = first_failure = None
    for seed in seeds:
        row = {"seed": seed, "members": {}}
        for member in MEMBERS:
            case, runs = run_member(models, seed, member)
            row["members"][member] = {
                "fault_kind": case.fault_kind,
                "topology": case.topology,
                "agents": {
                    a: {arm: outcome(ep) for arm, ep in arms.items()} for a, arms in runs.items()
                },
            }
            if first_success is None or first_failure is None:
                for agent in AGENTS:
                    for arm in ARMS:
                        passed = runs[agent][arm]["success"]
                        if (passed and first_success is None) or (
                            not passed and first_failure is None
                        ):
                            selected = {
                                "reason": "first_success" if passed else "first_failure",
                                "seed": seed,
                                "member": member,
                                "agent": agent,
                                "arm": arm,
                                "report": case.report,
                                "episodes": runs,
                                "fault_kind": case.fault_kind,
                                "topology": case.topology,
                            }
                            if passed:
                                first_success = selected
                            else:
                                first_failure = selected
        a, b = row["members"].values()
        if {a["fault_kind"], b["fault_kind"]} != {"loader", "exporter"} or a["topology"] != b[
            "topology"
        ]:
            raise ValueError("each pair must place the same incident in both layers")
        records.append(row)
    stats = {}
    for agent in AGENTS:
        stats[agent] = {arm: aggregate(records, agent, arm) for arm in ARMS}
        paired = dict.fromkeys(("both", "hint_only", "blind_only", "neither"), 0)
        for row in records:
            blind, hinted = (
                all(m["agents"][agent][arm]["success"] for m in row["members"].values())
                for arm in ARMS
            )
            category = {
                (True, True): "both",
                (False, True): "hint_only",
                (True, False): "blind_only",
                (False, False): "neither",
            }[blind, hinted]
            paired[category] += 1
        stats[agent]["paired"] = paired
    summary = {
        "pairs": len(records),
        "endpoints": 1000,
        "budget": BUDGET,
        "train_pairs": len(TRAIN),
        "agents": stats,
    }
    return {"summary": summary, "cases": records}, first_failure or first_success


def build(root):
    models = {agent: grant_policy.train(agent, list(TRAIN), root) for agent in AGENTS}
    model_hash = {key: digest(encode(value)) for key, value in models.items()}
    report, replay = compare(models, TEST)
    if model_hash != {key: digest(encode(value)) for key, value in models.items()}:
        raise ValueError("a checkpoint changed during held-out evaluation")
    report["design"] = {
        "study": "grant-source-v1",
        "train_seeds": list(TRAIN),
        "test_seeds": list(TEST),
        "order": ["seed ascending", "member a then b", *AGENTS, *ARMS],
        "checkpoint_sha256": model_hash,
        "device": "CPU",
        "replay_sha256": digest(encode(replay)),
    }
    files = {CHECKPOINTS / f"{agent}.json": encode(m) + "\n" for agent, m in models.items()}
    files[REPORT] = encode(report) + "\n"
    files[REPLAY] = encode(replay) + "\n"
    browser = {"summary": report["summary"], "replay": replay}
    files[BROWSER] = "window.GRANT_SOURCE_STUDY = " + encode(browser) + ";\n"
    return report["summary"], files


def add_commands(parser):
    sub = parser.add_subparsers(dest="grant_command", required=True)
    study = sub.add_parser("study", help="train and run the full paired comparison")
    mode = study.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write study artifacts")
    mode.add_argument("--check", action="store_true", help="reproduce and compare study artifacts")
    study.add_argument("--root", type=Path, default=Path.cwd(), help="Patchwork Lab checkout")
    for command in ("materialize", "episode"):
        item = sub.add_parser(
            command,
            help={
                "materialize": "write a runnable synthetic Python repository",
                "episode": "run one frozen source-repair agent and print the recording",
            }[command],
        )
        item.add_argument("--seed", type=int, default=TEST.start)
        item.add_argument("--member", choices=MEMBERS, default="a")
        if command == "materialize":
            item.add_argument("--output", required=True, type=Path)
        else:
            item.add_argument("--agent", choices=AGENTS, default=AGENTS[0])
            item.add_argument("--hint", action="store_true")
            item.add_argument(
                "--root", type=Path, default=Path.cwd(), help="Patchwork Lab checkout"
            )


def execute(args):
    if args.grant_command == "materialize":
        case = grant_repo.generate(args.seed, args.member, split="test")
        case.materialize(args.output)
        print(case.report)
        return 0
    if args.grant_command == "episode":
        model = json.loads((args.root / CHECKPOINTS / f"{args.agent}.json").read_text())
        episode = grant_policy.rollout(model, args.seed, args.member, file_hint=args.hint)
        print(json.dumps(episode, indent=2))
        return int(not episode["success"])
    start = perf_counter()
    summary, files = build(args.root)
    hashes = {str(p): digest(s) for p, s in files.items()}
    if args.check:
        for path, content in files.items():
            if (args.root / path).read_bytes() != content.encode():
                raise ValueError(f"reproduction differs for {path}")
        if json.loads((args.root / METADATA).read_text())["sha256"] != hashes:
            raise ValueError("recorded artifact digests differ")
    else:
        for path, content in files.items():
            dest = args.root / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(content.encode())
        metadata = {
            "python": platform.python_version(),
            "system": platform.system(),
            "machine": platform.machine(),
            "device": "CPU",
            "elapsed_seconds": round(perf_counter() - start, 3),
            "sha256": hashes,
        }
        (args.root / METADATA).write_text(json.dumps(metadata, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_commands(parser)
    try:
        return execute(parser.parse_args(argv))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
