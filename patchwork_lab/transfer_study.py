"""Zero-shot transfer of the released one-clue locator and both frozen repair policies."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from collections import Counter
from operator import itemgetter
from pathlib import Path

from . import consumer_learning, membership_policy, revision_learning
from .budget_scale_study import check_view
from .budget_study import LOCATOR_DIGEST
from .consumer_env import BUDGET, MEMBERS
from .corpus import json_line
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import FRESH_DIGEST, handoff, transition
from .membership_study import verify_tree
from .scale_study import AGENTS, RELEASE_DIGEST, digest
from .telemetry_env import TELEMETRY_VERSION, TelemetryEnv, reference_repair

FORMAT = "patchwork-telemetry-transfer-v1"
TEST = range(19000, 19064)
CHECKPOINTS = {"frozen": RELEASE_DIGEST, "fresh": FRESH_DIGEST}


def frozen_inputs(root):
    directory = root / "benchmarks"
    original = json.loads((directory / "membership-v1.json").read_bytes())
    locator = original["locator"].copy()
    claimed = locator.pop("checkpoint_sha256")
    if not digest(locator) == claimed == LOCATOR_DIGEST:
        raise ValueError("The frozen one-clue locator differs from its release.")
    models = {}
    for name, expected in CHECKPOINTS.items():
        contents = (directory / "transfer-checkpoints" / f"{name}.json").read_bytes()
        model = json.loads(contents)
        if not (
            hashlib.sha256(contents).hexdigest()
            == digest(model)
            == original["agents"][name]["checkpoint_sha256"]
            == expected
        ):
            raise ValueError(f"The {name} repair checkpoint differs from its release.")
        models[name] = model
    return locator, models, original["agents"]


def frozen_repair(env, initial, model):
    """Drive the released decision methods on native records; preserve an unsupported decision."""
    investigator = consumer_learning.Investigator(model["policy"], "trained")
    return run_repair(env, initial, investigator)


def run_repair(env, initial, investigator, *, get_links=itemgetter("links")):
    """Drive an investigator from a located report to the native environment's grade."""
    record = report = initial["data"]
    binding = None
    route, trace = [], []
    while links := get_links(record):
        index = investigator.select(record)
        component = links[index]["component"]
        step = transition(env, {"type": "inspect", "component": component})
        route.append(component)
        step["decision"] = dict(level=len(route), **investigator.describe(record, component))
        trace.append(step)
        if step["terminated"] or step["truncated"]:
            raise ValueError("An investigation ended without a terminal contract or a grade.")
        record = step["observation"]["data"]
        if "candidates" in record:
            binding = record
    edit = missing = evaluator_stop = None
    try:
        scope, edit = investigator.patch(report, binding, record)
    except KeyError as exc:
        # A lookup inside the actual policy can stop before an environment action exists.
        # Surface only a missing edit row; unrelated implementation errors must propagate.
        missing = exc.args[0]
        if missing != "edit:" + investigator.source["operation"] or missing in investigator.table:
            raise
        owner_key, owner = investigator.decisions[-1]
        if not owner_key.startswith("owner:"):
            raise ValueError("The policy failed before deciding a scope.") from exc
        scope = revision_learning.SCOPES[owner]
        evaluator_stop = transition(env, {"type": "abstain", "evidence": route})
        terminal = evaluator_stop
    else:
        # Parameterized edits carry their numeric operand to the same submission and replay.
        edit_fields = edit if isinstance(edit, dict) else {"edit": edit}
        edit = edit_fields["edit"]
        terminal = transition(
            env,
            {
                "type": "submit",
                "component": binding["candidates"][scope],
                **edit_fields,
                "evidence": route,
            },
        )
        trace.append({**terminal, "decision": {"scope": scope, **edit_fields}})
    grade = terminal["observation"]["data"]
    if not terminal["terminated"] or terminal["truncated"] or "passed" not in grade:
        raise ValueError("The evaluator requires the native terminal behavioral grade.")
    return dict(
        initial=initial,
        trace=trace,
        route=route,
        scope=scope,
        edit=edit,
        submitted=evaluator_stop is None,
        evaluator_stop=evaluator_stop,
        failure_stage="edit" if missing else (None if grade["passed"] else "grading"),
        reason=(
            f"The frozen repair policy has no decision row for {missing}."
            if missing
            else (None if grade["passed"] else "The submitted edit failed the native grade.")
        ),
        policy_key=missing,
        policy_decisions=[list(decision) for decision in investigator.decisions],
        success=grade["passed"],
        grade=grade,
    )


def run_control(seed, member):
    """Locate by ordinary public halving, then let the unit-aware reference repair the case."""
    env = TelemetryEnv()
    view, _ = env.reset(seed, member=member)
    while len(view["data"]["candidates"]) > 1:
        step = transition(env, {"type": "check_group", "group": "half"})
        view = step["observation"]
        if view["event"] != "group_check" or step["terminated"] or step["truncated"]:
            raise ValueError("The reference locator could not complete ordinary halving.")
    component = view["data"]["candidates"][0]
    initial = transition(env, {"type": "select_export", "component": component})["observation"]
    if initial["event"] != "report":
        raise ValueError("The reference locator did not open the failing export.")
    result = reference_repair(env, initial)
    if not result["success"] or result["grade"]["sibling_regressions"]:
        raise ValueError(f"The positive control failed on telemetry pair {seed}/{member}.")
    return {**result, "initial": initial, "submitted": True, "failure_stage": None}


def episode_row(member, episode, control):
    grade = episode["grade"]
    return dict(
        member=member,
        success=episode["success"],
        route_complete=grade["evidence_complete"],
        scope=episode["scope"],
        scope_correct=episode["scope"] == control["scope"],
        edit=episode["edit"],
        expected_scope=control["scope"],
        expected_edit=control["edit"],
        submitted=episode["submitted"],
        failure_stage=episode["failure_stage"],
        policy_key=episode.get("policy_key"),
        checks=grade["checks"],
        failures=grade["failures"],
        sibling_regressions=grade["sibling_regressions"],
    )


def summarize(pairs):
    episodes = [e for pair in pairs for e in pair]
    return dict(
        episodes=len(episodes),
        pairs=sum(all(e["success"] for e in pair) for pair in pairs),
        verified=sum(e["success"] for e in episodes),
        submitted=sum(e["submitted"] for e in episodes),
        route_complete=sum(e["route_complete"] for e in episodes),
        scope_correct=sum(e["scope_correct"] for e in episodes),
        consumer_regressions=sum(e["sibling_regressions"] for e in episodes),
        behavioral_checks=sum(e["checks"] for e in episodes),
        behavioral_failures=sum(e["failures"] for e in episodes),
        failure_stages=dict(Counter(e["failure_stage"] for e in episodes if not e["success"])),
    )


def search_view(run):
    checks = [
        {
            **check_view(i, step),
            "action": step["action"],
            "observation": step["observation"],
            "tested_exports": step["tested"],
            "retained_exports": step["retained"],
        }
        for i, step in enumerate(run["checks"], 1)
    ]
    return dict(
        initial=run["initial"],
        clue=run["initial"]["data"]["clue"],
        checks=checks,
        selected=run["selection"],
        export=run["export"],
    )


def compare(models, locator, seeds=TEST):
    seeds = tuple(seeds)
    if not seeds or tuple(sorted(set(seeds))) != seeds or not set(seeds).issubset(TEST):
        raise ValueError("Use distinct fresh transfer layouts in ascending seed order.")
    cases, replay = [], None
    for seed in seeds:
        env = TelemetryEnv()
        initial, _ = env.reset(seed, member=MEMBERS[0])
        search = membership_policy.locate(env, initial, locator)
        proof = verify_tree("guided", initial, locator, search)
        if not search["located"] or search["remaining"] != [search["export"]]:
            raise ValueError(f"The certified singleton did not open its report on layout {seed}.")
        episodes = {}
        for agent in AGENTS:
            for member in MEMBERS:
                native, report = handoff(seed, member, search, env_type=TelemetryEnv)
                episodes[agent, member] = frozen_repair(native, report, models[agent])
        controls = {member: run_control(seed, member) for member in MEMBERS}
        if any(
            item["initial"]["data"]["component"] != search["export"] for item in controls.values()
        ):
            raise ValueError("The independent locator identified a different export.")
        case = dict(
            seed=seed,
            export=search["export"],
            located=search["located"],
            clue=initial["data"]["clue"]["signal"],
            checks=len(search["checks"]),
            bound=proof,
            agents={
                name: [episode_row(m, episodes[name, m], controls[m]) for m in MEMBERS]
                for name in AGENTS
            },
            control=[episode_row(m, controls[m], controls[m]) for m in MEMBERS],
        )
        cases.append(case)
        if replay is None:
            first = next((k for k, ep in episodes.items() if not ep["success"]), None)
            if first is not None:
                agent, member = first
                replay = dict(
                    seed=seed,
                    agent=agent,
                    member=member,
                    selection="first_failure",
                    pair=case,
                    localization=search_view(search),
                    episode=episodes[first],
                    control=controls[member],
                )
    scores = dict(
        layouts=len(cases),
        locator=dict(
            located=sum(c["located"] for c in cases),
            checks=sum(c["checks"] for c in cases),
            max_checks=max(c["checks"] for c in cases),
            histogram=dict(sorted(Counter(str(c["checks"]) for c in cases).items())),
            exports_verified=sum(c["bound"]["exports_verified"] for c in cases),
            max_possible_checks=max(c["bound"]["max_checks"] for c in cases),
        ),
        agents={name: summarize([c["agents"][name] for c in cases]) for name in AGENTS},
        control=summarize([c["control"] for c in cases]),
        first_failure={k: replay[k] for k in ("seed", "agent", "member")} if replay else None,
    )
    return scores, cases, replay


def artifacts(root):
    locator, models, agents = frozen_inputs(root)
    scores, cases, replay = compare(models, locator)
    if digest(locator) != LOCATOR_DIGEST or any(
        digest(models[name]) != expected for name, expected in CHECKPOINTS.items()
    ):
        raise ValueError("The transfer evaluation changed a frozen checkpoint.")
    report = dict(
        format=FORMAT,
        generator_version=TELEMETRY_VERSION,
        config=dict(
            test_seed_range=[TEST.start, TEST.stop - 1],
            manifest_sha256=digest(list(TEST)),
            exports_per_layout=EXPORTS,
            group_budget=GROUP_BUDGET,
            repair_budget=BUDGET,
            members=list(MEMBERS),
            agents=list(AGENTS),
            target_training_episodes=0,
            replay_order=(
                "Ascending layout seed, level-eight then scale-trained agent, member A then B."
            ),
        ),
        locator={**locator, "checkpoint_sha256": LOCATOR_DIGEST},
        agents=agents,
        scores=scores,
    )
    return {**report, "cases": cases}, {**report, "replay": replay}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="standalone repository root")
    parser.add_argument("--check", action="store_true", help="reproduce scorecard and replay bytes")
    parser.add_argument(
        "--metadata", type=Path, help="record CPU runtime and artifact fingerprints"
    )
    args = parser.parse_args(argv)
    if args.check and args.metadata:
        parser.error("use --metadata only when recording a run")
    start = time.perf_counter()
    report, browser = artifacts(args.root)
    outputs = {
        "benchmarks/transfer-v1.json": json_line(report) + "\n",
        "site/transfer-data.js": "globalThis.PATCHWORK_TRANSFER = " + json_line(browser) + ";\n",
    }
    for filename, output in outputs.items():
        path, content = args.root / filename, output.encode()
        if args.check:
            if not path.is_file() or path.read_bytes() != content:
                parser.exit(1, f"Transfer artifact differs: {path}\n")
        else:
            path.write_bytes(content)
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
