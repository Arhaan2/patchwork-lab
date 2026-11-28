"""Reproduce the matched-scope benchmark, browser transitions and recorded decisions."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .corpus import json_line
from .scope_learning import (
    CONTEXTS,
    DEFAULT_LAYOUTS,
    FORMAT,
    POLICY_SEEDS,
    PROBES,
    SCOPES,
    cases,
    evaluate,
    fit,
    new_table,
    replay,
    run,
)


def _browser_case(seed: int, member: str) -> dict:
    # Exhaust the small interface on fresh live instances. An inspection changes the
    # observable evidence and cost. The submitted patch alone determines grading.
    contexts, costs = [], []
    outcomes = None
    for probe in range(len(PROBES)):
        repairs = []
        for edit in range(len(SCOPES)):
            result = run(seed, member, new_table(), forced=(probe, edit))
            repairs.append(
                [
                    result["terminal_cents"],
                    result["healthy_regressions"],
                    result["healthy_siblings"],
                ]
            )
        contexts.append(result["context"])
        costs.append(result["inspection_cents"])
        if outcomes is None:
            outcomes = repairs
        elif outcomes != repairs:
            raise ValueError(
                "browser export requires scope grading independent of prior inspection"
            )
    return {"contexts": contexts, "costs": costs, "repairs": outcomes}


def _replay_options(seed: int, member: str) -> dict:
    """Store each possible observation once, including both actual graded submissions."""
    probes = []
    for index in range(len(PROBES)):
        result = run(seed, member, new_table(), forced=(index, 0), trace=True)
        inspected = PROBES[index] != "skip"
        probes.append(
            {
                "context": result["context"],
                "transition": result["trace"][0] if inspected else None,
                "frame": result["frames"][1] if inspected else None,
            }
        )
    submissions = []
    for index in range(len(SCOPES)):
        result = run(seed, member, new_table(), forced=(0, index), trace=True)
        submissions.append({"transition": result["trace"][-1], "frame": result["frames"][-1]})
    # Sign all eight paths from independent runs. The browser test verifies the
    # reconstruction, including recorded citations and rejected patches.
    trace_hashes = []
    for probe in range(len(PROBES)):
        pair = []
        for edit in range(len(SCOPES)):
            path = run(seed, member, new_table(), forced=(probe, edit), trace=True)
            # All path fields are JSON-invariant across Python and JS after
            # encoding the environment's reward floats as integer cents.
            signature = [{**t, "reward": round(100 * t["reward"])} for t in path["trace"]]
            pair.append(hashlib.sha256(json_line(signature).encode()).hexdigest())
        trace_hashes.append(pair)
    return {
        "seed": seed,
        "member": member,
        "initial": result["initial"],
        "frame": result["frames"][0],
        "probes": probes,
        "submissions": submissions,
        "trace_hashes": trace_hashes,
    }


def artifacts() -> tuple[dict, dict]:
    runs = []
    for policy_seed in POLICY_SEEDS:
        checkpoint = fit(policy_seed=policy_seed)
        validation, test = evaluate(checkpoint, split="validation"), evaluate(checkpoint)
        runs.append(
            {
                "policy_seed": policy_seed,
                "training": checkpoint["training"],
                "validation": validation,
                "test": test,
            }
        )
        if policy_seed == POLICY_SEEDS[0]:
            release = checkpoint
    first = runs[0]
    report = {
        "study_version": 1,
        "generator_version": release["generator_version"],
        "configuration": release["config"],
        "device": "cpu",
        "selection": (
            "Freeze after one pass through training layouts. Validation and test layouts "
            "are disjoint from training."
        ),
        "task": (
            "Both members of each matched layout have the same report. Choose one optional "
            "record to inspect, then submit the shared or local patch."
        ),
        "learning": (
            "Two epsilon-greedy decisions. Credit the chosen inspection with the full "
            "episode return and the chosen scope with the submission reward."
        ),
        "metric": (
            "Number of held-out pairs for which both repairs pass the target and every "
            "sibling fixture. Healthy regressions count previously passing sibling "
            "components that fail after the edit."
        ),
        "runs": runs,
    }
    heldout = cases(DEFAULT_LAYOUTS, "test")
    seed = heldout[0][0]
    browser = {
        "version": 1,
        "format": FORMAT,
        "generator_version": release["generator_version"],
        "config": release["config"],
        "probes": list(PROBES),
        "contexts": list(CONTEXTS),
        "scopes": list(SCOPES),
        "published": {
            "checkpoint_sha256": hashlib.sha256(json_line(release).encode()).hexdigest(),
            "policies": first["test"]["policies"],
            "training": first["training"],
            "validation": first["validation"]["policies"]["trained"],
        },
        "test_signature": first["test"]["manifest_sha256"],
        "replays": replay(release, seed)["members"],
        "replay_options": [_replay_options(seed, member) for member in SCOPES],
    }
    for split in ("train", "test"):
        browser[split] = [
            _browser_case(seed, member) for seed, member in cases(DEFAULT_LAYOUTS, split)
        ]
    return report, browser


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="reproduce and compare both release artifacts"
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    report, browser = artifacts()
    outputs = {
        "benchmarks/scope-v1.json": json.dumps(report, indent=2) + "\n",
        "site/scope-data.js": "window.PATCHWORK_SCOPE = " + json_line(browser) + ";\n",
    }
    for relative, contents in outputs.items():
        path = args.root / relative
        if args.check:
            if not path.is_file() or path.read_bytes() != contents.encode("utf-8"):
                parser.exit(1, f"Scope study artifact differs: {path}\n")
        else:
            path.write_bytes(contents.encode("utf-8"))
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
