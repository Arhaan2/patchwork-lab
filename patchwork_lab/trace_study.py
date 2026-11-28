"""Reproduce the four-case study, its browser transitions and its replay options."""

from __future__ import annotations

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path

from .corpus import json_line
from .trace_env import MEMBERS
from .trace_learning import (
    DEFAULT_LAYOUTS,
    FORMAT,
    MODES,
    PLANS,
    ROWS,
    SEEDS,
    cases,
    empty,
    evaluate,
    fit,
    replay,
    run,
)


def browser_case(seed, member):
    # Generate source/sibling observations and every scope × edit grade independently.
    # The choice of inspected records affects citations, not the applied code.
    repairs = []
    for owner, edit in product(range(2), repeat=2):
        trial = run(seed, member, empty(), forced=(0, 0, 2, owner, edit))
        repairs.append(
            [
                trial["terminal_cents"],
                trial["wrong_owner"],
                trial["wrong_edit"],
                trial["healthy_regressions"],
            ]
        )
    return {
        "member": member,
        "sibling": trial["owner_cue"],
        "source": trial["edit_cue"],
        "healthy": trial["healthy_siblings"],
        "repairs": repairs,
    }


def replay_options(seed):
    # Intern repeated nested records. Every one of the 192 paths is captured
    # from a fresh simulator, including wrong decisions and incomplete citations.
    pool, memo = [], {}

    def pack(value):
        if not isinstance(value, (dict, list)):
            return value
        key = json_line(value)
        if key not in memo:
            encoded = (
                [[k, pack(v)] for k, v in value.items()]
                if isinstance(value, dict)
                else [pack(v) for v in value]
            )
            memo[key] = len(pool)
            pool.append([int(isinstance(value, dict)), encoded])
        return [memo[key]]

    groups = []
    for member in MEMBERS:
        paths = []
        for decisions in product(range(2), range(2), range(len(PLANS)), range(2), range(2)):
            path = run(seed, member, empty(), forced=decisions, trace=True)
            paths.append(pack(path)[0])
        groups.append({"record": browser_case(seed, member), "paths": paths})
    return {"groups": groups, "pool": pool}


def artifacts():
    runs = []
    for policy_seed in SEEDS:
        checkpoint = fit(policy_seed=policy_seed)
        runs.append(
            {
                "policy_seed": policy_seed,
                "training": checkpoint["training"],
                "validation": evaluate(checkpoint, split="validation"),
                "test": evaluate(checkpoint),
            }
        )
        if policy_seed == SEEDS[0]:
            release = checkpoint
    report = {
        "study_version": 1,
        "generator_version": release["generator_version"],
        "config": release["config"],
        "runtime": {
            "interpreter": "CPython 3.12",
            "device": "CPU",
            "dependencies": "standard library",
        },
        "selection": (
            "Freeze after one pass through the training split. "
            "Each layout and its four members stay together."
        ),
        "metric": (
            "A layout passes if all four repairs satisfy the target and sibling contracts "
            "and cite the complete trace."
        ),
        "policy": (
            "A single reward-trained table chooses whether to read each optional side record, "
            "which records to inspect at the binding, the repair owner, and the source edit. "
            "Following the selected links and citing inspected IDs are deterministic. Credit "
            "selected navigation actions with episode return and selected repair actions with "
            "the submission reward."
        ),
        "controls": (
            "Mask the sibling or source observation in the frozen policy immediately before "
            "its corresponding repair decision. All policies use identical layouts and budgets."
        ),
        "runs": runs,
    }
    first = runs[0]
    seed = cases(DEFAULT_LAYOUTS, "test")[0][0]
    browser = {
        "format": FORMAT,
        "generator_version": release["generator_version"],
        "config": release["config"],
        "rows": ROWS,
        "plans": PLANS,
        "modes": MODES,
        "members": MEMBERS,
        "published": {
            "policies": first["test"]["policies"],
            "training": release["training"],
            "validation": first["validation"]["policies"]["trained"],
            "checkpoint_sha256": hashlib.sha256(json_line(release).encode()).hexdigest(),
        },
        "test_signature": first["test"]["manifest_sha256"],
        "replays": replay(release, seed)["members"],
        "replay_options": replay_options(seed),
    }
    # Many layouts yield the same observable cues and grader totals. Keep their
    # trial order and multiplicity while shipping each transition record once.
    records, index = [], {}
    for split in ("train", "test"):
        ids = []
        for layout, member in cases(DEFAULT_LAYOUTS, split):
            record = browser_case(layout, member)
            key = json_line(record)
            if key not in index:
                index[key] = len(records)
                records.append(record)
            ids.append(index[key])
        browser[split] = ids
    browser["records"] = records
    return report, browser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--check", action="store_true", help="reproduce and compare checked-in data"
    )
    args = parser.parse_args()
    report, browser = artifacts()
    for relative, content in (
        ("benchmarks/trace-v1.json", json.dumps(report, indent=2) + "\n"),
        ("site/trace-data.js", "window.PATCHWORK_TRACE = " + json_line(browser) + ";\n"),
    ):
        path = args.root / relative
        if args.check:
            if not path.is_file() or path.read_bytes() != content.encode():
                parser.exit(1, f"Trace study artifact differs: {path}\n")
        else:
            path.write_bytes(content.encode())
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
