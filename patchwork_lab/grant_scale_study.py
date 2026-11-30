"""Test published grant repair agents and a frozen search policy on 4,000 callable exports."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

from . import grant_choice, grant_localize, grant_repo
from . import unnamed_grant_study as pilot
from .grant_choice_study import savings

AGENTS = pilot.AGENTS
MEMBERS = pilot.MEMBERS
ARMS = ("unnamed", "named", "manifest", "learned")
TEST = range(45000, 45064)
ENDPOINTS = 4000
GROUP_BUDGET = 12
REPORT = Path("benchmarks/grant-scale-v1.json")
REPLAY = Path("benchmarks/grant-scale-replay.json")
METADATA = Path("benchmarks/grant-scale-run.json")
BROWSER = Path("site/grant-scale-data.js")
LOCATOR_SHA256 = "ded6474332650e146f3d664e2295d088ca5b05e23e66bf5478dfb03d4f50c17d"


def load_locator(root):
    if hashlib.sha256((root / grant_choice.CHECKPOINT).read_bytes()).hexdigest() != LOCATOR_SHA256:
        raise ValueError("scale study requires the frozen 1,000-endpoint locator checkpoint")
    return grant_choice.load_model(root)


def episode(checkpoint, seed, member, arm, locator_model):
    if arm not in ARMS:
        raise ValueError("unknown search method")
    if arm in pilot.ARMS:
        ep = grant_localize.rollout(
            checkpoint, seed, member, arm, endpoint_count=ENDPOINTS, group_budget=GROUP_BUDGET
        )
        ep["manifest_reads"] = 0
        return ep
    return grant_choice.episode(
        checkpoint,
        seed,
        member,
        arm,
        locator_model,
        endpoint_count=ENDPOINTS,
        group_budget=GROUP_BUDGET,
    )


def bound_for(case, locator_model):
    return {
        arm: grant_choice.certify(
            case, "halving" if arm == "unnamed" else arm, locator_model, GROUP_BUDGET
        )
        for arm in ("unnamed", "manifest", "learned")
    }


def evaluate(models, locator_model, seed, member):
    # Run every locator and patch on its own pristine copy. Only the scorer uses fault labels.
    runs = {
        agent: {arm: episode(models[agent], seed, member, arm, locator_model) for arm in ARMS}
        for agent in AGENTS
    }
    case = grant_repo.generate(seed, member, endpoint_count=ENDPOINTS)
    for arms in runs.values():
        for arm, ep in arms.items():
            pilot.validate_episode(ep, case, seed, member, arm, GROUP_BUDGET)
            if ep["grade"]["checks"]["healthy_endpoints"]["total"] != ENDPOINTS - 1:
                raise ValueError("grader did not exercise all other exports")
            if arm in ("manifest", "learned") and ep["manifest_eligible"] != len(
                case.partner_routes
            ):
                raise ValueError("the manifest changed between matched runs")
    return case, runs


def summarize(rows):
    summary = pilot.summarize(rows)
    summary.update(endpoints=ENDPOINTS, group_budget=GROUP_BUDGET)
    for agent in AGENTS:
        scores = summary["agents"][agent]
        for arm in ("manifest", "learned"):
            scores[arm] = pilot.arm_score(rows, agent, arm)
        for arm in ARMS:
            scores[arm]["manifest_reads"] = sum(
                member["agents"][agent][arm]["manifest_reads"]
                for row in rows
                for member in row["members"].values()
            )
        scores["savings"] = {arm: savings(rows, agent, arm) for arm in ("unnamed", "manifest")}
    summary["bound"] = {
        arm: {
            "positions": sum(row["bound"][arm]["positions"] for row in rows),
            "max_checks": max(row["bound"][arm]["max_checks"] for row in rows),
        }
        for arm in ("unnamed", "manifest", "learned")
    }
    return summary


def compare(models, locator_model, seeds):
    seeds = tuple(seeds)
    if not seeds or list(seeds) != sorted(set(seeds)) or min(seeds) < TEST.start:
        raise ValueError("use distinct ascending fresh scale seeds")
    rows = []
    replay = None
    for seed in seeds:
        row = {"seed": seed, "members": {}}
        for member in MEMBERS:
            case, runs = evaluate(models, locator_model, seed, member)
            if member == MEMBERS[0]:
                row["bound"] = bound_for(case, locator_model)
                manifest = case.partner_routes
            elif case.partner_routes != manifest:
                raise ValueError("paired members must have identical public eligibility")
            compact = {
                agent: {
                    arm: {**pilot.outcome(ep), "manifest_reads": ep["manifest_reads"]}
                    for arm, ep in arms.items()
                }
                for agent, arms in runs.items()
            }
            row["members"][member] = {
                "route": case.reported_route,
                "topology": case.topology,
                "fault_kind": case.fault_kind,
                "fault_path": case.fault_path,
                "agents": compact,
            }
            for agent in AGENTS:
                for arm in ARMS:
                    passed = runs[agent][arm]["success"]
                    if replay is None or (not passed and replay["reason"] == "first_success"):
                        replay = {
                            "reason": "first_success" if passed else "first_failure",
                            "seed": seed,
                            "member": member,
                            "agent": agent,
                            "arm": arm,
                            "episodes": runs,
                            "fault_kind": case.fault_kind,
                            "topology": case.topology,
                        }
        a, b = row["members"].values()
        if (
            a["route"] != b["route"]
            or a["topology"] != b["topology"]
            or {a["fault_kind"], b["fault_kind"]} != {"loader", "exporter"}
        ):
            raise ValueError("unmatched grant incidents")
        rows.append(row)
    return {"summary": summarize(rows), "cases": rows}, replay


def build(root):
    models = pilot.load_models(root)
    locator_model = load_locator(root)
    before = pilot.encode([models, locator_model])
    report, replay = compare(models, locator_model, TEST)
    if pilot.encode([models, locator_model]) != before:
        raise ValueError("a frozen checkpoint changed during evaluation")
    transfer = {
        "checkpoint_sha256": LOCATOR_SHA256,
        "training_endpoints": 1000,
        "training_pairs": locator_model["pairs"],
        "denominator": locator_model["denominator"],
    }
    report["summary"]["transfer"] = transfer
    report["design"] = {
        "study": "grant-scale-v1",
        "test_seeds": list(TEST),
        "device": "CPU",
        "file_hint": False,
        "selection_order": ["seed ascending", list(MEMBERS), list(AGENTS), list(ARMS)],
        "checkpoint_file_sha256": pilot.HASHES,
        "locator": transfer,
        "replay_sha256": pilot.digest(pilot.encode(replay)),
    }
    return report["summary"], {
        REPORT: pilot.encode(report) + "\n",
        REPLAY: pilot.encode(replay) + "\n",
        BROWSER: "window.GRANT_SCALE_STUDY = "
        + pilot.encode({"summary": report["summary"], "replay": replay})
        + ";\n",
    }


def add_commands(parser):
    sub = parser.add_subparsers(dest="grant_scale_command", required=True)
    study = sub.add_parser("study", help="evaluate all four search conditions")
    mode = study.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    play = sub.add_parser("episode", help="run a single frozen agent")
    materialize = sub.add_parser(
        "materialize", help="write the native repository and public manifest"
    )
    for command in (play, materialize):
        command.add_argument("--seed", type=int, default=TEST.start)
        command.add_argument("--member", choices=MEMBERS, default=MEMBERS[0])
    materialize.add_argument("--output", required=True, type=Path)
    materialize.add_argument(
        "--endpoint-count", type=int, choices=(1000, ENDPOINTS), default=ENDPOINTS
    )
    play.add_argument("--agent", choices=AGENTS, default=AGENTS[0])
    play.add_argument("--arm", choices=ARMS, default=ARMS[0])
    for command in (study, play):
        command.add_argument("--root", type=Path, default=Path.cwd(), help="Patchwork Lab checkout")


def execute(args):
    if args.grant_scale_command == "materialize":
        case = grant_repo.generate(args.seed, args.member, endpoint_count=args.endpoint_count)
        case.materialize(args.output, include_manifest=True)
        print(grant_localize.UNNAMED_REPORT)
        return 0
    if args.grant_scale_command == "episode":
        ep = episode(
            pilot.load_models(args.root)[args.agent],
            args.seed,
            args.member,
            args.arm,
            load_locator(args.root),
        )
        print(json.dumps(ep, indent=2))
        return int(not ep["success"])
    start = perf_counter()
    summary, files = build(args.root)
    pilot.verify_or_write(
        args.root, files, METADATA, check=args.check, elapsed=perf_counter() - start
    )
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
    raise SystemExit(main())
