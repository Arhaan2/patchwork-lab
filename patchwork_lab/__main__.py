"""Command line and JSON Lines agent protocol for Patchwork Lab."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import (
    consumer_learning,
    grant_choice_study,
    grant_scale_study,
    grant_source_study,
    profile_learning,
    registry_learning,
    revision_learning,
    scope_learning,
    trace_learning,
    unnamed_grant_study,
)
from .baseline import run_baseline
from .consumer_env import ConsumerEnv
from .corpus import SPLITS, benchmark, json_line, specifications
from .environment import RepairEnv
from .experiment import ExperimentConfig, evaluate, fit, load_checkpoint, save_json, unpack
from .factor_env import FactorEnv
from .filter_env import FilterEnv
from .governing_env import GoverningEnv
from .group_choice_env import GroupChoiceEnv
from .learning import ACTION_LABELS, run_policy
from .localization_env import LocalizationEnv
from .profile_env import ProfileEnv
from .registry_env import MEMBERS as REGISTRY_MEMBERS
from .registry_env import RegistryEnv
from .revision_env import MEMBERS as REVISION_MEMBERS
from .revision_env import RevisionEnv
from .scale_env import ScaleEnv
from .scope_env import ScopeEnv
from .source_env import SourcePatchEnv
from .telemetry_env import TelemetryEnv
from .tenant_env import TenantEnv
from .trace_env import MEMBERS as TRACE_MEMBERS
from .trace_env import TraceEnv
from .two_clue_policy import TwoClueEnv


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


def session(
    env: RepairEnv | ScopeEnv | TraceEnv | RevisionEnv | LocalizationEnv,
    seed: int,
    **reset_options: str,
) -> int:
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
    grant_choice_study.add_commands(
        sub.add_parser("grant-choice", help="compare three searches for a failing export")
    )
    grant_scale_study.add_commands(
        sub.add_parser("grant-scale", help="find and repair a fault among 4,000 exports")
    )
    grant_source_study.add_commands(
        sub.add_parser("grant-source", help="investigate a partner export in a Python repository")
    )
    unnamed_grant_study.add_commands(
        sub.add_parser("unnamed-grant", help="find the affected export and repair its source")
    )
    studies = (
        (
            "scope",
            "investigate a shared rule or a local override",
            ScopeEnv,
            scope_learning,
            scope_learning.SCOPES,
        ),
        (
            "trace",
            "trace a retention failure and repair its owner and source",
            TraceEnv,
            trace_learning,
            TRACE_MEMBERS,
        ),
        (
            "revision",
            "follow the active export revision through five records and repair its policy",
            RevisionEnv,
            revision_learning,
            REVISION_MEMBERS,
        ),
        (
            "registry",
            "resolve a handler from the export schema and registry, then repair its policy",
            RegistryEnv,
            registry_learning,
            REGISTRY_MEMBERS,
        ),
        (
            "profile",
            "follow the export profile to its retention rule or the handler default",
            ProfileEnv,
            profile_learning,
            profile_learning.MEMBERS,
        ),
        (
            "consumer",
            "trace a retention rule to its inheriting consumer and choose the repair scope",
            ConsumerEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "scale",
            "investigate one member of a 1,000-endpoint retention layout",
            ScaleEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "localization",
            "locate the failing export with group checks, then investigate and repair it",
            LocalizationEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "group-choice",
            "choose a batch group to check, identify the failing export, and repair it",
            GroupChoiceEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "two-clue",
            "use two batch reports to locate a simulated export and repair its retention policy",
            TwoClueEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "telemetry",
            "locate a faulty telemetry export and repair its unit conversion",
            TelemetryEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "factor",
            "diagnose a telemetry conversion and repair its direction or numeric scale",
            FactorEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "governing",
            "trace the active consumer schema and cite the unit contract for a factor repair",
            GoverningEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "source-patch",
            "investigate a telemetry converter and submit a cited Python source patch",
            SourcePatchEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "tenant-isolation",
            "trace a synthetic export audit and repair its tenant filter",
            TenantEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
        (
            "filter-writing",
            "write a row filter for a synthetic tenant export with explicit partner grants",
            FilterEnv,
            consumer_learning,
            consumer_learning.MEMBERS,
        ),
    )
    for name, description, environment, learning, members in studies:
        study = sub.add_parser(name, help=description)
        study.set_defaults(environment=environment, learning=learning)
        commands = study.add_subparsers(dest="study_command", required=True)
        interact = commands.add_parser("agent", help="open one case over JSON Lines")
        if name in (
            "group-choice",
            "two-clue",
            "telemetry",
            "factor",
            "governing",
            "source-patch",
            "tenant-isolation",
            "filter-writing",
        ):
            interact.epilog = (
                'To choose half membership, send {"type":"check_group","group":"assigned_half",'
                '"exports":[...]} with half the current candidates, rounded down, in any order.'
            )
        if name == "source-patch":
            interact.epilog += (
                ' After inspecting the contract, send {"type":"submit","edit":"source",'
                '"component":"<binding>","source":"<module>","evidence":[...],'
                '"citation":"<inspected contract>"}. Define convert(reading) with one integer '
                "return expression. Optional module constants and the operators +, -, *, // "
                "are supported."
            )
        if name == "tenant-isolation":
            interact.epilog += (
                ' After inspecting the consumer contract, submit {"type":"submit",'
                '"edit":"tenant_only","component":"<shared or local binding>",'
                '"evidence":["<ordered inspection IDs>"],"citation":"<inspected consumer ID>"}.'
            )
        if name == "filter-writing":
            interact.epilog += (
                ' Submit {"type":"submit","edit":"source","source":"<predicate module>",'
                '"component":"<binding>","evidence":["<ordered inspection IDs>"],'
                '"citation":"<inspected consumer ID>"}. Define include(owner, requester, grants) '
                "with a single boolean return expression. Grants are the active export's "
                "explicit partner permissions."
            )
        if name == "two-clue":
            interact.add_argument(
                "--mask-secondary", action="store_true", help="show only the original batch clue"
            )
        if name == "factor":
            interact.add_argument(
                "--mask-contract", action="store_true", help="hide the unit contract during repair"
            )
        interact.add_argument("--seed", type=int, default=17, help="ownership layout seed")
        interact.add_argument(
            "--member",
            choices=members,
            required=True,
            help="select the simulated case (the report alone is sent to the agent)",
        )
        if name in (
            "scale",
            "localization",
            "group-choice",
            "two-clue",
            "telemetry",
            "factor",
            "governing",
            "source-patch",
            "tenant-isolation",
            "filter-writing",
        ):
            # These studies run matched-checkpoint experiments through their study modules.
            continue
        fit_cmd = commands.add_parser(
            "train", help="learn inspection and repair choices from rewards"
        )
        fit_cmd.add_argument(
            "--layouts",
            type=int,
            default=learning.DEFAULT_LAYOUTS,
            help="number of layout seeds before the whole-layout split",
        )
        fit_cmd.add_argument("--policy-seed", type=int, default=17)
        if name != "scope":
            fit_cmd.add_argument(
                "--episodes",
                type=int,
                help="freeze after this many episodes (defaults to the full training split)",
            )
        fit_cmd.add_argument("--output", type=Path, default=Path(f"outputs/{name}-policy.json"))
        evaluate_cmd = commands.add_parser(
            "evaluate", help="compare frozen policies on held-out layouts"
        )
        evaluate_cmd.add_argument("--split", choices=("validation", "test"), default="test")
        evaluate_cmd.add_argument(
            "--cases", action="store_true", help="include individual outcomes"
        )
        replay_cmd = commands.add_parser(
            "replay", help="replay all members of one layout with a frozen policy"
        )
        replay_cmd.add_argument("--seed", type=int, required=True, help="ownership layout seed")
        for cmd in (evaluate_cmd, replay_cmd):
            cmd.add_argument("--checkpoint", required=True, type=Path)
            cmd.add_argument(
                "--output", type=Path, help="write JSON to this file (defaults to stdout)"
            )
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
        if args.command == "grant-choice":
            return grant_choice_study.execute(args)
        if args.command == "grant-scale":
            return grant_scale_study.execute(args)
        if args.command == "grant-source":
            return grant_source_study.execute(args)
        if args.command == "unnamed-grant":
            return unnamed_grant_study.execute(args)
        if hasattr(args, "study_command"):
            if args.study_command == "agent":
                options = {
                    key: getattr(args, key)
                    for key in ("mask_secondary", "mask_contract")
                    if hasattr(args, key)
                }
                return session(
                    args.environment(budget=args.learning.BUDGET, **options),
                    args.seed,
                    member=args.member,
                )
            if args.study_command == "train":
                prefix = {"episodes": args.episodes} if hasattr(args, "episodes") else {}
                checkpoint = args.learning.fit(
                    policy_seed=args.policy_seed, layouts=args.layouts, **prefix
                )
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
            if args.study_command == "evaluate":
                result = args.learning.evaluate(
                    checkpoint, include_cases=args.cases, split=args.split
                )
            else:
                result = args.learning.replay(checkpoint, args.seed)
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
