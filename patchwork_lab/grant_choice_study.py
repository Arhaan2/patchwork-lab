"""Compare frozen source repairs with three search policies on new partner-export incidents."""

import argparse
import json
import random
from pathlib import Path
from time import perf_counter

from . import grant_choice, grant_repo, unnamed_grant_study
from .grant_choice import ARMS
from .grant_source_study import AGENTS, MEMBERS, digest, encode

TEST = range(44000, 44064)
REPORT = Path("benchmarks/grant-choice-v1.json")
REPLAY = Path("benchmarks/grant-choice-replay.json")
METADATA = Path("benchmarks/grant-choice-run.json")
BROWSER = Path("site/grant-choice-data.js")


def savings(rows, agent, baseline):
    """Paired calls saved by learned search. Resample entire layouts, including both members."""
    deltas = []
    for row in rows:
        pair = [m["agents"][agent] for m in row["members"].values()]
        deltas.append(
            sum(
                p[baseline]["endpoint_executions"] - p["learned"]["endpoint_executions"]
                for p in pair
            )
        )
    n = len(deltas)
    per_episode = [d / len(MEMBERS) for d in deltas]
    rng = random.Random(43121)
    estimates = sorted(sum(rng.choices(per_episode, k=n)) / n for _ in range(2000))
    return {
        "total": sum(deltas),
        "pair_mean": sum(deltas) / n,
        "mean_per_episode": sum(per_episode) / n,
        "pairs_saved": sum(d > 0 for d in deltas),
        "pairs_tied": deltas.count(0),
        "pairs_costlier": sum(d < 0 for d in deltas),
        "ci95": [estimates[49], estimates[1949]],
    }


def summarize(rows, locator):
    agents = {}
    for agent in AGENTS:
        stats = {}
        for arm in ARMS:
            stat = unnamed_grant_study.arm_score(rows, agent, arm)
            stat["manifest_reads"] = sum(
                m["agents"][agent][arm]["manifest_reads"]
                for row in rows
                for m in row["members"].values()
            )
            stats[arm] = stat
        stats["savings"] = {baseline: savings(rows, agent, baseline) for baseline in ARMS[:2]}
        agents[agent] = stats
    bounds = {
        arm: {
            "positions": sum(row["bounds"][arm]["positions"] for row in rows),
            "max_checks": max(row["bounds"][arm]["max_checks"] for row in rows),
        }
        for arm in ARMS
    }
    return {
        "pairs": len(rows),
        "endpoints": 1000,
        "group_budget": 10,
        "repair_budget": 24,
        "agents": agents,
        "training": locator,
        "bound_by_arm": bounds,
    }


def _select(replay, seed, member, case, runs):
    def selected(reason, agent, arm, number=None):
        return {
            "reason": reason,
            "agent": agent,
            "arm": arm,
            "group_number": number,
            "member": member,
            "seed": seed,
            "fault_kind": case.fault_kind,
            "topology": case.topology,
            "episodes": runs,
        }

    if replay and replay["reason"] == "first_failure":
        return replay
    for agent in AGENTS:
        for arm in ARMS:
            if not runs[agent][arm]["success"]:
                return selected("first_failure", agent, arm)
    if replay and replay["reason"] == "first_group_difference":
        return replay
    for agent in AGENTS:
        learned = runs[agent]["learned"]["group_steps"]
        manifest = runs[agent]["manifest"]["group_steps"]
        for n, (a, b) in enumerate(zip(learned, manifest, strict=False), 1):
            if a["members"] != b["members"]:
                return selected("first_group_difference", agent, "learned", n)
    return replay or selected("first_success", AGENTS[0], "learned")


def compare(models, locator, seeds):
    rows, replay = [], None
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds) <= set(TEST):
        raise ValueError("use distinct ascending held-out group-choice seeds")
    for seed in seeds:
        row = {"seed": seed, "members": {}}
        for member in MEMBERS:
            case = grant_repo.generate(seed, member)
            if member == MEMBERS[0]:
                row["bounds"] = {arm: grant_choice.certify(case, arm, locator, 10) for arm in ARMS}
                eligible = case.partner_routes
            elif case.partner_routes != eligible:
                raise ValueError("the public manifest changed between pair members")
            runs = {}
            records = {}
            for agent in AGENTS:
                runs[agent], records[agent] = {}, {}
                for arm in ARMS:
                    ep = grant_choice.episode(models[agent], seed, member, arm, locator)
                    unnamed_grant_study.validate_episode(ep, case, seed, member, arm, 10)
                    if any(len(g["members"]) != g["checked"] for g in ep["group_steps"]):
                        raise ValueError(
                            "group members differ from native endpoint execution count"
                        )
                    ep["manifest_eligible"] = len(eligible)
                    records[agent][arm] = unnamed_grant_study.outcome(ep) | {
                        "manifest_reads": ep["manifest_reads"]
                    }
                    runs[agent][arm] = ep
            row["members"][member] = {
                "fault_kind": case.fault_kind,
                "route": case.reported_route,
                "fault_path": case.fault_path,
                "topology": case.topology,
                "agents": records,
            }
            replay = _select(replay, seed, member, case, runs)
        a, b = row["members"].values()
        if (
            a["route"] != b["route"]
            or a["topology"] != b["topology"]
            or {a["fault_kind"], b["fault_kind"]} != {"loader", "exporter"}
        ):
            raise ValueError("pair does not represent both causes on a matched layout")
        rows.append(row)
    return {"cases": rows, "summary": summarize(rows, locator)}, replay


def build(root):
    models = unnamed_grant_study.load_models(root)
    locator = grant_choice.train()
    frozen = encode([models, locator])
    report, replay = compare(models, locator, TEST)
    if encode([models, locator]) != frozen:
        raise ValueError("a frozen policy changed during testing")
    report["design"] = {
        "study": "grant-choice-v1",
        "test_seeds": list(TEST),
        "repair_checkpoint_sha256": unnamed_grant_study.HASHES,
        "locator_file_sha256": digest(encode(locator) + "\n"),
        "device": "CPU",
        "replay_sha256": digest(encode(replay)),
        "file_hint": False,
        "selection_order": [
            "first failure, else first learned/manifest group divergence, else first success",
            "seed ascending",
            list(MEMBERS),
            list(AGENTS),
            list(ARMS),
        ],
        "savings_ci": "2,000 paired layout bootstrap draws, seed 43121; calls per episode",
    }
    files = {
        REPORT: encode(report) + "\n",
        REPLAY: encode(replay) + "\n",
        grant_choice.CHECKPOINT: encode(locator) + "\n",
        BROWSER: "window.GRANT_CHOICE_STUDY = "
        + encode({"summary": report["summary"], "replay": replay})
        + ";\n",
    }
    return report["summary"], files


def add_commands(parser):
    commands = parser.add_subparsers(dest="choice_command", required=True)
    study = commands.add_parser(
        "study", help="fit the locator and reproduce the matched comparison"
    )
    group = study.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    episode = commands.add_parser("episode", help="inspect one recorded search and repair")
    episode.add_argument("--seed", type=int, default=TEST.start)
    episode.add_argument("--member", choices=MEMBERS, default="a")
    episode.add_argument("--agent", choices=AGENTS, default="frozen")
    episode.add_argument("--arm", choices=ARMS, default="learned")
    for command in (study, episode):
        command.add_argument("--root", type=Path, default=Path.cwd(), help="Patchwork Lab checkout")


def execute(args):
    if args.choice_command == "episode":
        model = unnamed_grant_study.load_models(args.root)[args.agent]
        ep = grant_choice.episode(
            model, args.seed, args.member, args.arm, grant_choice.load_model(args.root)
        )
        print(json.dumps(ep, indent=2))
        return int(not ep["success"])
    start = perf_counter()
    summary, files = build(args.root)
    unnamed_grant_study.verify_or_write(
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
