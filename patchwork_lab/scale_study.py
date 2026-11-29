"""Pilot and reproduce the paired 3,000-layout retention repair study on CPU."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from collections import Counter, deque
from itertools import product
from pathlib import Path

from . import consumer_learning as consumer
from . import revision_learning as paired
from .consumer_env import BUDGET, LEVELS, MEMBERS
from .corpus import json_line
from .learning import PolicyRng
from .scale_env import SCALE_VERSION, ScaleEnv, audit

FORMAT = "patchwork-scale-study-v1"
AGENTS = ("frozen", "fresh")
SPLITS = {"train": range(2000), "validation": range(2000, 2500), "test": range(2500, 3000)}
PILOT_SEEDS = range(3000, 3024)
ENDPOINTS = 1000
POLICY_SEED = 17
# Published byte digest in the original site/consumer-data.js. Checking the whole checkpoint
# also authenticates the old training prefix and hyperparameters, before reading scaled records.
RELEASE_DIGEST = "5504b5322bd444b1b64e1c9f29f1fedca91776312eafa4a19281c2d68b470e55"


def digest(value):
    return hashlib.sha256(json_line(value).encode()).hexdigest()


def released_checkpoint():
    model = consumer.fit(policy_seed=POLICY_SEED)
    consumer.validate(model)
    if digest(model) != RELEASE_DIGEST:
        raise ValueError("The original seed-17 level-eight checkpoint failed authentication.")
    return model


def run_episode(seed, member, table, *, mode="trained", rng=None, seen=0, trace=False):
    if rng is not None and (seed not in SPLITS["train"] or mode != "trained"):
        raise ValueError("Scale policy updates require a designated training layout.")
    return paired.rollout(
        ScaleEnv(), consumer.Investigator(table, mode, rng, seen), seed, member, trace
    )


def public_inventory(seed):
    """Count reachable components through public inspect actions in an audit episode."""
    env = ScaleEnv(budget=20000)
    report, _ = env.reset(seed, member=MEMBERS[0])
    queue = deque(link["component"] for link in report["data"]["links"])
    visited, counts = set(), Counter()
    while queue:
        component = queue.popleft()
        if component in visited:
            continue
        visited.add(component)
        obs, _, terminated, truncated, _ = env.step({"type": "inspect", "component": component})
        if terminated or truncated or obs["event"] != "inspection":
            raise ValueError(f"Unreachable component in pilot layout {seed}: {component}")
        record = obs["data"]
        counts[record["kind"]] += 1
        if bool(record["links"]) == (record["kind"] == LEVELS[-1]):
            raise ValueError(f"Unexpected terminal record in pilot layout {seed}: {component}")
        queue.extend(link["component"] for link in record["links"])
    return tuple(counts[level] for level in LEVELS)


def pilot():
    counts = Counter()
    classes = Counter()
    for seed in PILOT_SEEDS:
        measured = public_inventory(seed)
        inventory = audit(seed)
        if measured != tuple(inventory["signature"]) or measured[-1] != ENDPOINTS:
            raise ValueError(f"Public reachability disagrees with the inventory on {seed}.")
        counts["endpoints"] += measured[-1]
        counts["reachable_records"] += sum(measured)
        scopes = []
        for member in MEMBERS:
            row = run_episode(
                seed, member, paired.empty(consumer.ROWS), mode="reference", trace=True
            )
            if not row["success"] or not row["route_correct"] or row["route"] != inventory["route"]:
                raise ValueError(f"Reference failed to solve pilot {seed}/{member}.")
            counts["reference_repairs"] += 1
            classes[row["repair_class"]] += 1
            scopes.append(row["scope"])
            for scope, edit in product(paired.SCOPES, paired.EDITS):
                if scope == row["scope"] and edit == row["edit"]:
                    continue
                env = ScaleEnv()
                env.reset(seed, member=member)
                for action in row["trace"][:-1]:
                    env.step(action["action"])
                binding = row["trace"][3]["observation"]["data"]
                obs, _, terminated, truncated, _ = env.step(
                    dict(
                        type="submit",
                        component=binding["candidates"][scope],
                        edit=edit,
                        evidence=row["route"],
                    )
                )
                if (
                    obs["event"] != "submission"
                    or not terminated
                    or truncated
                    or obs["data"]["passed"]
                    or not obs["data"]["evidence_complete"]
                ):
                    raise ValueError(f"Incorrect repair accepted on pilot {seed}/{member}.")
                counts["counterfactuals"] += 1
        if set(scopes) != set(paired.SCOPES):
            raise ValueError(f"Pilot pair {seed} did not require opposite patch destinations.")
    if len(classes) != 4:
        raise ValueError("The pilot failed to exercise all four scope/edit cases.")
    return dict(
        layouts=len(PILOT_SEEDS),
        episodes=len(PILOT_SEEDS) * 2,
        first_seed=PILOT_SEEDS.start,
        last_seed=PILOT_SEEDS.stop - 1,
        **counts,
        repair_classes=dict(sorted(classes.items())),
    )


def training_order(seed):
    return sorted(MEMBERS, key=lambda m: hashlib.sha256(f"revisions/{seed}/{m}".encode()).digest())


def mistake(row):
    for level, correct in enumerate(row["first_choice_correct"], 1):
        if not correct:
            return dict(level=level, reason=LEVELS[level - 1], fanout=row["fanouts"][level - 1])
    if not row["owner_correct"]:
        return dict(level=9, reason="patch scope", fanout=2)
    if not row["edit_correct"]:
        return dict(level=9, reason="source edit", fanout=2)
    if not row["success"]:
        return dict(level=9, reason="behavioral checks or citations", fanout=None)
    return None


def scored_episode(seed, member, table):
    outcome = run_episode(seed, member, table, trace=True)
    transitions = outcome.pop("trace")
    del outcome["initial"]
    grade = transitions[-1]["observation"]["data"]
    outcome.update(
        fanouts=[len(t["decision"]["candidates"]) for t in transitions[:-1]],
        checks=grade["checks"],
        failed_checks=grade["failures"],
        target_passed=grade["target_passed"],
        actions=len(transitions),
    )
    return outcome


def score(rows):
    summary = consumer.summarize(rows)
    stages = {level: {} for level in LEVELS}
    mistakes = dict.fromkeys(
        (*LEVELS, "patch scope", "source edit", "behavioral checks or citations"), 0
    )
    for row in rows:
        first = mistake(row)
        if first:
            mistakes[first["reason"]] += 1
        reached = True
        for name, fanout, correct in zip(
            LEVELS, row["fanouts"], row["first_choice_correct"], strict=True
        ):
            bucket = stages[name].setdefault(
                str(fanout), dict(reached=0, correct=0, first_mistakes=0)
            )
            if reached:
                bucket["reached"] += 1
                bucket["correct"] += correct
                bucket["first_mistakes"] += not correct
            reached &= correct
    return dict(
        **summary,
        first_mistakes=mistakes,
        by_stage_fanout=stages,
        checks=sum(r["checks"] for r in rows),
        failed_checks=sum(r["failed_checks"] for r in rows),
        targets_passed=sum(r["target_passed"] for r in rows),
        actions_histogram=dict(sorted(Counter(str(r["actions"]) for r in rows).items())),
    )


def inventory_summary(seeds):
    shape_counts = Counter()
    counts, manifest = [], []
    for seed in seeds:
        item = audit(seed)
        signature = item["signature"]
        total = item["endpoints"]
        if total != ENDPOINTS or total != signature[-1]:
            raise ValueError(f"Incomplete endpoint inventory on layout {seed}.")
        shape_counts["/".join(map(str, signature))] += 1
        counts.append(total)
        manifest.append([seed, signature, item["route"], item["fanouts"]])
    return dict(
        layouts=len(seeds),
        endpoints=sum(counts),
        min_endpoints=min(counts),
        max_endpoints=max(counts),
        shape_counts=dict(sorted(shape_counts.items())),
        manifest_sha256=digest(manifest),
    )


def train():
    table = paired.empty(consumer.ROWS)
    rng, seen = PolicyRng(POLICY_SEED), 0
    training_repairs = 0
    manifests = []
    for seed in SPLITS["train"]:
        for member in training_order(seed):
            outcome = run_episode(seed, member, table, rng=rng, seen=seen)
            training_repairs += outcome["success"]
            seen += 1
            manifests.append([seed, member])
    model = dict(
        format="patchwork-scale-policy-v1",
        generator_version=SCALE_VERSION,
        policy=table,
        config=dict(
            policy_seed=POLICY_SEED, budget=BUDGET, warmup=paired.WARMUP, epsilon=paired.EPSILON
        ),
        training=dict(
            split="train",
            episodes=seen,
            layouts=len(SPLITS["train"]),
            manifest_sha256=digest(manifests),
        ),
    )
    return model, training_repairs


def compare(models, split):
    if split not in ("validation", "test"):
        raise ValueError("Frozen comparisons must use a held-out split.")
    rows = {name: [] for name in AGENTS}
    runs = {name: [] for name in AGENTS}
    matches = dict.fromkeys(("both", "frozen_only", "fresh_only", "neither"), 0)
    first_failure = None
    for seed in SPLITS[split]:
        paired_ok = []
        for name in AGENTS:
            pair = [scored_episode(seed, m, models[name]["policy"]) for m in MEMBERS]
            rows[name].extend(pair)
            runs[name].append("".join("1" if row["success"] else "0" for row in pair))
            paired_ok.append(all(row["success"] for row in pair))
            for row in pair:
                if not row["success"] and first_failure is None:
                    first_failure = dict(
                        seed=seed, member=row["member"], agent=name, split=split, **mistake(row)
                    )
        key = ("neither", "fresh_only", "frozen_only", "both")[2 * paired_ok[0] + paired_ok[1]]
        matches[key] += 1
    return dict(
        policies={name: score(outcomes) for name, outcomes in rows.items()},
        head_to_head=matches,
        first_failure=first_failure,
        manifest_sha256=digest([[seed, m] for seed in SPLITS[split] for m in MEMBERS]),
        episode_pass_bits={name: "".join(bits) for name, bits in runs.items()},
    )


def replay(models, validation, test):
    first = test["first_failure"] or validation["first_failure"]
    seed = first["seed"] if first else SPLITS["test"].start
    recorded = {}
    for name in AGENTS:
        members = [run_episode(seed, m, models[name]["policy"], trace=True) for m in MEMBERS]
        recorded[name] = dict(seed=seed, members=members, divergence=paired.divergences(members))
        split = first["split"] if first else "test"
        scorecard = test if split == "test" else validation
        offset = (seed - SPLITS[split].start) * len(MEMBERS)
        expected = scorecard["episode_pass_bits"][name][offset : offset + len(MEMBERS)]
        actual = "".join("1" if m["success"] else "0" for m in members)
        if actual != expected:
            raise ValueError(f"Replay diverged from recorded held-out results on {seed}/{name}.")
    return dict(
        seed=seed,
        split=first["split"] if first else "test",
        selection="first_failure" if first else "first_success",
        first_failure=first,
        agents=recorded,
    )


def artifacts(pilot_report):
    inventory = {split: inventory_summary(seeds) for split, seeds in SPLITS.items()}
    shapes = [set(result["shape_counts"]) for result in inventory.values()]
    if any(left & right for i, left in enumerate(shapes) for right in shapes[i + 1 :]):
        raise ValueError("A structural layout family crossed split boundaries.")
    frozen = released_checkpoint()
    fresh, training_repairs = train()
    models = {"frozen": frozen, "fresh": fresh}
    labels = ("Frozen level-eight agent", "Freshly trained agent")
    agents = {
        name: dict(
            label=label,
            checkpoint_sha256=digest(model),
            training_episodes=model["training"]["episodes"],
            training_layouts=model["training"]["layouts"],
            policy_seed=POLICY_SEED,
        )
        for (name, model), label in zip(models.items(), labels, strict=True)
    }
    validation = compare(models, "validation")
    test = compare(models, "test")
    example = replay(models, validation, test)
    if any(digest(model) != agents[name]["checkpoint_sha256"] for name, model in models.items()):
        raise ValueError("A scoring or replay run mutated a frozen checkpoint.")
    report = dict(
        format=FORMAT,
        generator_version=SCALE_VERSION,
        config=dict(
            layouts=sum(len(s) for s in SPLITS.values()),
            endpoints_per_layout=ENDPOINTS,
            levels=list(LEVELS),
            budget=BUDGET,
            policy_seed=POLICY_SEED,
            splits={name: len(seeds) for name, seeds in SPLITS.items()},
            seed_ranges={name: [seeds.start, seeds.stop - 1] for name, seeds in SPLITS.items()},
            endpoint_definition=(
                "A distinct reachable terminal consumer contract. "
                "The named failing export is additional."
            ),
            replay_order=(
                "First failing test layout by ascending seed, frozen then fresh, member a then b. "
                "If only validation fails, use its first failure. Otherwise replay the first test "
                "pair."
            ),
            fresh_training=(
                "One pass from an empty level-eight table with terminal reward and the original "
                "exploration schedule. Both checkpoints fixed before validation."
            ),
            fanout_metric=(
                "Episodes reaching a stage with all preceding first choices correct, "
                "grouped by the number of public candidates."
            ),
        ),
        pilot=pilot_report,
        inventory=inventory,
        agents=agents,
        training=dict(
            fresh_repairs_with_exploration=training_repairs,
            manifest_sha256=fresh["training"]["manifest_sha256"],
        ),
        validation=validation,
        test=test,
        replay_selection={k: v for k, v in example.items() if k != "agents"},
    )
    return report, {**report, "replay": example}, models


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("pilot", "run"), default="run")
    parser.add_argument(
        "--check", action="store_true", help="regenerate and compare the published bytes"
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository or output root")
    parser.add_argument(
        "--checkpoints", type=Path, help="export both authenticated/scored checkpoints"
    )
    parser.add_argument(
        "--metadata", type=Path, help="write machine details and timing for this execution"
    )
    args = parser.parse_args(argv)
    if args.command == "pilot" and (args.check or args.checkpoints or args.metadata):
        parser.error("artifact and checkpoint options apply to the full run")
    start = time.perf_counter()
    pilot_report = pilot()
    print("Pilot passed: " + json_line(pilot_report), flush=True)
    if args.command == "pilot":
        return 0
    report, browser, models = artifacts(pilot_report)
    outputs = {
        "benchmarks/scale-v1.json": json.dumps(report, indent=2) + "\n",
        "site/scale-data.js": "globalThis.PATCHWORK_SCALE = " + json_line(browser) + ";\n",
    }
    for filename, content in outputs.items():
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode():
                parser.exit(1, f"Scale study artifact differs: {path}\n")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
    if args.checkpoints:
        args.checkpoints.mkdir(parents=True, exist_ok=True)
        for name, model in models.items():
            (args.checkpoints / f"{name}.json").write_bytes(json_line(model).encode())
    if args.metadata:
        metadata = dict(
            format=FORMAT,
            interpreter=platform.python_implementation(),
            python=platform.python_version(),
            operating_system=platform.system(),
            os_release=platform.release(),
            machine=platform.machine(),
            device="CPU",
            dependencies="Python standard library",
            elapsed_seconds=round(time.perf_counter() - start, 3),
            artifact_sha256={
                f: hashlib.sha256(body.encode()).hexdigest() for f, body in outputs.items()
            },
        )
        args.metadata.write_text(json.dumps(metadata, indent=2) + "\n")
    print(
        json_line(
            dict(test_pairs=report["test"]["head_to_head"], replay=report["replay_selection"])
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
