"""Command line and JSON Lines agent protocol for Patchwork Lab."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .baseline import run_baseline
from .corpus import SPLITS, benchmark, json_line, specifications
from .environment import RepairEnv
from .experiment import ExperimentConfig, evaluate, fit, load_checkpoint, save_json, unpack
from .learning import ACTION_LABELS, run_policy
from .scope_env import ScopeEnv
from .scope_learning import BUDGET as SCOPE_BUDGET
from .scope_learning import DEFAULT_LAYOUTS
from .scope_learning import evaluate as evaluate_scope
from .scope_learning import fit as fit_scope
from .scope_learning import replay as replay_scope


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


def session(env: RepairEnv | ScopeEnv, seed: int, **reset_options: str) -> int:
    """A single episode over stdin/stdout. Flush each response for pipe clients."""
    observation, info = env.reset(seed=seed, **reset_options)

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
    scope = sub.add_parser(
        "scope", help="investigate whether a shared rule or local override needs repair"
    )
    scope_sub = scope.add_subparsers(dest="scope_command", required=True)
    scope_agent = scope_sub.add_parser(
        "agent", help="open one matched-case environment over JSON Lines"
    )
    scope_agent.add_argument("--seed", type=int, default=17, help="ownership layout seed")
    scope_agent.add_argument(
        "--member",
        choices=("shared", "local"),
        required=True,
        help="select the paired case to launch (the agent sees only the report)",
    )
    scope_train = scope_sub.add_parser(
        "train", help="learn inspection and repair choices from episode rewards"
    )
    scope_train.add_argument(
        "--layouts",
        type=int,
        default=DEFAULT_LAYOUTS,
        help="number of layout seeds in the window before splitting whole pairs",
    )
    scope_train.add_argument("--policy-seed", type=int, default=17)
    scope_train.add_argument("--output", type=Path, default=Path("outputs/scope-policy.json"))
    scope_test = scope_sub.add_parser(
        "evaluate", help="compare frozen investigators on the same held-out pairs"
    )
    scope_test.add_argument("--split", choices=("validation", "test"), default="test")
    scope_test.add_argument("--cases", action="store_true", help="include per-layout outcomes")
    scope_replay = scope_sub.add_parser(
        "replay", help="replay both members of one layout with a frozen investigator"
    )
    scope_replay.add_argument("--seed", type=int, required=True, help="ownership layout seed")
    for cmd in (scope_test, scope_replay):
        cmd.add_argument("--checkpoint", required=True, type=Path)
        cmd.add_argument("--output", type=Path, help="write JSON to this file (defaults to stdout)")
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
    train = sub.add_parser("train", help="learn a repair selection policy from training rewards")
    train.add_argument("--policy-seed", type=int, default=17)
    train.add_argument(
        "--epsilon", type=float, default=0.15, help="probability of an exploratory choice"
    )
    train.add_argument("--budget", type=int, default=24)
    train.add_argument("--output", type=Path, default=Path("outputs/policy.json"))
    score = sub.add_parser("evaluate", help="score a frozen checkpoint against paired baselines")
    score.add_argument("--checkpoint", type=Path, required=True)
    score.add_argument("--split", choices=("validation", "test"), default="test")
    score.add_argument(
        "--cases", action="store_true", help="include decisions for individual seeds"
    )
    score.add_argument("--output", type=Path, help="write the scorecard to a file")
    rollout = sub.add_parser("rollout", help="replay a single episode with a frozen checkpoint")
    rollout.add_argument("--checkpoint", type=Path, required=True)
    rollout.add_argument("--seed", type=int, required=True)
    rollout.add_argument("--format", choices=("text", "json"), default="text")
    bench.add_argument("--budget", type=int, default=24)
    for item in (manifest, bench, demos, train):
        item.add_argument("--start", type=int, default=0)
        item.add_argument(
            "--count", type=int, default=3000, help="seed window before split filtering"
        )
        item.add_argument("--depth", choices=("mixed", "7", "8"), default="mixed")
        item.add_argument("--leaves", type=int, default=1000)
        if item is not train:
            item.add_argument("--split", choices=("all", *SPLITS), default="all")
    demos.set_defaults(split="train")
    args = parser.parse_args(argv)
    try:
        if args.command == "scope":
            if args.scope_command == "agent":
                return session(ScopeEnv(budget=SCOPE_BUDGET), args.seed, member=args.member)
            if args.scope_command == "train":
                checkpoint = fit_scope(policy_seed=args.policy_seed, layouts=args.layouts)
                save_json(args.output, checkpoint)
                print(
                    json.dumps(
                        {"checkpoint": str(args.output), "training": checkpoint["training"]},
                        indent=2,
                    )
                )
                return 0
            if args.output and args.output.resolve() == args.checkpoint.resolve():
                raise ValueError("the output must differ from the input checkpoint")
            checkpoint = load_checkpoint(args.checkpoint)
            if args.scope_command == "evaluate":
                result = evaluate_scope(checkpoint, include_cases=args.cases, split=args.split)
            else:
                result = replay_scope(checkpoint, args.seed)
            if args.output:
                save_json(args.output, result)
            else:
                print(json.dumps(result, indent=2))
            return 0
        if args.command == "train":
            config = ExperimentConfig(
                start=args.start,
                count=args.count,
                depth=args.depth,
                leaves=args.leaves,
                budget=args.budget,
                policy_seed=args.policy_seed,
                epsilon=args.epsilon,
            )
            checkpoint = fit(config)
            save_json(args.output, checkpoint)
            print(
                json.dumps(
                    {
                        "checkpoint": str(args.output),
                        "training": checkpoint["training"],
                        "validation_curve": checkpoint["validation_curve"],
                    },
                    indent=2,
                )
            )
            return 0
        if args.command == "evaluate":
            if args.output and args.output.resolve() == args.checkpoint.resolve():
                raise ValueError("the scorecard output must differ from the checkpoint")
            checkpoint = load_checkpoint(args.checkpoint)
            scorecard = evaluate(checkpoint, args.split, include_cases=args.cases)
            if args.output:
                save_json(args.output, scorecard)
            else:
                print(json.dumps(scorecard, indent=2))
            return 0
        if args.command == "rollout":
            config, policy = unpack(load_checkpoint(args.checkpoint))
            spec = next(specifications(args.seed, 1, config.depth, config.leaves))
            episode = run_policy(spec, policy, budget=config.budget, collect_trace=True)
            if args.format == "json":
                print(json.dumps(episode, indent=2))
            else:
                print(f"Seed {spec['seed']} | {spec['split']} | {episode['family']}")
                for entry in episode["trace"]:
                    action = entry["action"]
                    print(f"  {action['type']} {action['component']}")
                if episode["action"] is not None:
                    print(ACTION_LABELS[episode["action"]])
                    print(episode["edit"].rstrip())
                verdict = "Verified" if episode["success"] else "Unsolved"
                print(
                    f"{verdict} in {episode['steps']} actions. "
                    f"{episode['failures']} failures across {episode['checks']} grading checks."
                )
            return int(not episode["success"])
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
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    try:
        raise SystemExit(cli())
    except BrokenPipeError:
        # A downstream JSONL consumer may intentionally read a prefix.
        sys.stdout.close()
