"""Command line and JSON Lines agent protocol for Patchwork Lab."""

from __future__ import annotations

import argparse
import json
import sys

from .baseline import run_baseline
from .corpus import SPLITS, benchmark, json_line, specifications
from .environment import RepairEnv


def replay(trace: dict) -> dict:
    report = trace["initial"]["data"]
    frames = [
        {
            "kind": "report",
            "label": "Failed policy check",
            "detail": report["summary"],
            "data": report,
        }
    ]
    for entry in trace["trace"]:
        action = entry["action"]
        data = entry["observation"]["data"]
        component = action.get("component", "")
        if action["type"] == "inspect":
            frame = {
                "kind": "inspect",
                "label": "Inspect policy source" if data.get("source") else "Inspect component",
                "detail": component,
                "data": data,
            }
        elif action["type"] == "check":
            frame = {
                "kind": "verify",
                "label": "Preview fixture",
                "detail": f"Evaluate the reported fixture for {component}.",
                "data": data,
            }
        else:
            frames.append(
                {
                    "kind": "patch",
                    "label": "Submit source repair",
                    "detail": component,
                    "data": {"source": action["source"], "evidence": action["evidence"]},
                }
            )
            frame = {
                "kind": "verify",
                "label": "Regression verdict",
                "detail": "The grader evaluated the submitted repair.",
                "data": data,
            }
        frames.append(frame)
    return {
        "title": "Patchwork Lab",
        "seed": trace["seed"],
        "depth": report["depth"],
        "leaves": report["leaves"],
        "budget": trace["initial_info"]["budget"],
        "outcome": "Verified" if trace["success"] else "Unsolved",
        "frames": frames,
    }


def session(env: RepairEnv, seed: int) -> int:
    """A single episode over stdin/stdout. Flush each response for pipe clients."""
    observation, info = env.reset(seed=seed)

    def respond(observation: dict, reward: float, terminated: bool, truncated: bool, info: dict):
        print(
            json_line(
                dict(
                    observation=observation,
                    reward=reward,
                    terminated=terminated,
                    truncated=truncated,
                    info=info,
                )
            ),
            flush=True,
        )

    respond(observation, 0.0, False, False, info)
    for line in sys.stdin:
        try:
            action = json.loads(line)
        except (ValueError, RecursionError):
            # Bad input consumes the same budget as an unknown action.
            action = None
        observation, reward, terminated, truncated, info = env.step(action)
        respond(observation, reward, terminated, truncated, info)
        if terminated or truncated:
            break
    return 0


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="patchwork-lab", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run the scripted reference and show its trace")
    demo.add_argument("--format", choices=("text", "json", "replay-js"), default="text")
    agent = sub.add_parser("agent", help="read one JSON action per line and return transitions")
    for item in (demo, agent):
        item.add_argument("--seed", type=int, default=17)
        item.add_argument("--depth", type=int, choices=(7, 8), default=8)
        item.add_argument("--leaves", type=int, default=1000)
        item.add_argument("--budget", type=int, default=24)
    manifest = sub.add_parser("manifest", help="write one reproducible episode spec per JSON line")
    demos = sub.add_parser(
        "demonstrations", help="stream graded reference trajectories as JSON Lines"
    )
    bench = sub.add_parser("benchmark", help="run the reference against a corpus and grade repairs")
    bench.add_argument("--budget", type=int, default=24)
    for item in (manifest, bench, demos):
        item.add_argument("--start", type=int, default=0)
        item.add_argument(
            "--count", type=int, default=3000, help="seed window before split filtering"
        )
        item.add_argument("--depth", choices=("mixed", "7", "8"), default="mixed")
        item.add_argument("--leaves", type=int, default=1000)
        item.add_argument("--split", choices=("all", *SPLITS), default="all")
    demos.set_defaults(split="train")
    args = parser.parse_args(argv)
    try:
        if args.command in ("manifest", "benchmark", "demonstrations"):
            specs = specifications(args.start, args.count, args.depth, args.leaves, args.split)
            if args.command == "manifest":
                for spec in specs:
                    print(json_line(spec))
                return 0
            if args.command == "demonstrations":
                for spec in specs:
                    env = RepairEnv(depth=spec["depth"], leaves=spec["leaves"])
                    run = run_baseline(env, seed=spec["seed"])
                    if not run["success"]:
                        raise ValueError(f"reference did not solve seed {spec['seed']}")
                    print(json_line({"spec": spec, "episode": run}))
                return 0
            config = {key: value for key, value in vars(args).items() if key != "command"}
            metrics = benchmark(specs, args.budget)
            print(json.dumps({"configuration": config, **metrics}, indent=2))
            return int(metrics["unsolved"] > 0)
        env = RepairEnv(depth=args.depth, leaves=args.leaves, budget=args.budget)
        if args.command == "agent":
            return session(env, args.seed)
        result = run_baseline(env, seed=args.seed)
        if args.format == "json":
            print(json.dumps(result, indent=2))
        elif args.format == "replay-js":
            # Encoded as an external data script so the replay works on file://.
            print("window.PATCHWORK_REPLAY = " + json.dumps(replay(result), indent=2) + ";")
        else:
            report = result["initial"]["data"]
            print(
                f"Seed {args.seed} | {report['family']} | {args.depth} levels | "
                f"{args.leaves} components"
            )
            print(report["summary"])
            print(f"  Fixture {json.dumps(report['fixture'])}")
            print(f"  Expected {report['expected']!r}, observed {report['actual']!r}")
            for frame in replay(result)["frames"][1:]:
                print(f"  {frame['label']} — {frame['detail']}")
                if frame["data"].get("source"):
                    print(frame["data"]["source"].rstrip())
                if frame["label"] == "Regression verdict":
                    print("  " + json_line(frame["data"]))
            print(
                f"{'Verified' if result['success'] else 'Unsolved'} in {result['steps']} actions."
            )
        return int(not result["success"])
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    try:
        raise SystemExit(cli())
    except BrokenPipeError:
        # A downstream JSONL consumer may intentionally read a prefix.
        sys.stdout.close()
