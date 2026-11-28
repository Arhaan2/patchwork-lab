"""Reproduce training, frozen scoring, and the standalone browser investigation."""

from __future__ import annotations

import argparse
import hashlib
import json
from itertools import groupby
from pathlib import Path

from .corpus import json_line
from .revision_env import (
    LEVELS,
    MEMBERS,
    REVISION_VERSION,
    RevisionEnv,
    compact_case,
    layout_signature,
)
from .revision_learning import (
    DEFAULT_LAYOUTS,
    EDITS,
    FORMAT,
    MODES,
    ROWS,
    SCOPES,
    SEEDS,
    cases,
    evaluate,
    fit,
    replay,
)


def browser_course():
    # Intern identical observable subtrees, retaining the order of all visible
    # candidates. The table of patch grades lives outside the policy inputs.
    nodes, node_ids, grades, grade_ids = [], {}, [], {}

    def intern(value, rows, ids):
        if value not in ids:
            ids[value] = len(rows)
            rows.append(value)
        return ids[value]

    def encode(case, member):
        episode = case["members"][member]
        expected = episode["report"]["expected"]

        def visit(record):
            links = record["links"]
            if not links:
                node = (-1, EDITS.index("bound" if record["operation"] == "max" else "threshold"))
            else:
                selector = (
                    episode["manifest_selector"]
                    if record["component"] == case["manifest"]
                    else record["selector"]
                )
                match = next(i for i, link in enumerate(links) if link["key"] == selector)
                # The only binding feature sent to the ranker is a comparison
                # between an observed sibling contract and the opening report.
                owner = (
                    int(record["sibling_expected"] != expected)
                    if "sibling_expected" in record
                    else -1
                )
                node = (
                    match,
                    owner,
                    *(visit(case["records"][link["component"]]) for link in links),
                )
            return intern(node, nodes, node_ids)

        matrix = []
        for scope in SCOPES:
            for edit in EDITS:
                grade = episode["grade_table"][scope][edit]
                matrix.append(
                    (
                        int(grade["failures"] == 0),
                        int(grade["scope_correct"]),
                        int(grade["edit_correct"]),
                        grade["sibling_regressions"],
                    )
                )
        return (
            visit(episode["report"]),
            MEMBERS.index(member),
            intern(tuple(matrix), grades, grade_ids),
            SCOPES.index(episode["scope"]) * 2 + EDITS.index(episode["edit"]),
        )

    dataset = {}
    for split in ("train", "test"):
        rows = []
        for seed, pair in groupby(cases(DEFAULT_LAYOUTS, split), key=lambda x: x[0]):
            case = compact_case(seed)
            rows.extend(encode(case, member) for _, member in pair)
        dataset[split] = rows
    return {**dataset, "nodes": nodes, "grades": grades}


def replay_fixture(seed):
    case = compact_case(seed)
    fixture = {
        "seed": seed,
        "manifest": case["manifest"],
        "records": case["records"],
        "members": {},
    }
    # For a five-read trajectory in this tree the grade depends on the length
    # of the active prefix and on the submitted patch. Capture every combination
    # through step(). The two lists of cited/read IDs are attached at replay time.
    for member in MEMBERS:
        options = []
        for prefix in range(len(LEVELS) + 1):
            patches = []
            for scope in SCOPES:
                for edit in EDITS:
                    env = RevisionEnv()
                    initial, _ = env.reset(seed, member)
                    record = initial["data"]
                    evidence = []
                    while record["links"]:
                        if "candidates" in record:
                            destination = record["candidates"][scope]
                        link = next(
                            link
                            for link in record["links"]
                            if (link["key"] == record["selector"]) == (len(evidence) != prefix)
                        )
                        evidence.append(link["component"])
                        obs, *_ = env.step({"type": "inspect", "component": evidence[-1]})
                        record = obs["data"]
                    verdict, *_ = env.step(
                        {
                            "type": "submit",
                            "component": destination,
                            "edit": edit,
                            "evidence": evidence,
                        }
                    )
                    grade = verdict["data"]
                    del grade["evidence"], grade["first_choices"]
                    patches.append(grade)
            options.append(patches)
        fixture["members"][member] = {
            "initial": initial,
            "selector": case["members"][member]["manifest_selector"],
            "grades": options,
        }
    return fixture


def artifacts():
    runs = []
    for index, policy_seed in enumerate(SEEDS):
        model = fit(policy_seed=policy_seed)
        runs.append(
            {
                "policy_seed": policy_seed,
                "training": model["training"],
                "validation": evaluate(model, split="validation"),
                "test": evaluate(model),
            }
        )
        if index == 0:
            release = model
    seed = cases(DEFAULT_LAYOUTS, "test")[0][0]
    report = {
        "format": FORMAT,
        "generator_version": REVISION_VERSION,
        "config": release["config"],
        "runtime": {
            "interpreter": "CPython 3.12",
            "device": "CPU",
            "dependencies": "standard library",
        },
        "policy": (
            "A single contextual bandit ranks every displayed link by whether its key equals the "
            "observed selector. It chooses the shared or local destination from the observed "
            "sibling contract and the edit from the observed source operation. All seven decisions "
            "receive only the terminal +1/-1 reward."
        ),
        "exploration": (
            "During exploration, an episode samples one shared link preference and independently "
            "explores each repair decision. Evaluation uses greedy mean reward with ties resolved "
            "in display order."
        ),
        "protocol": (
            "One pass over the training pairs. Freeze before scoring. Layout IDs and five-stage "
            "fanout signatures are disjoint across training, validation and test. Which stages "
            "branch three ways is randomized subject to 0–1 on train, 2 on validation and 3 on "
            "test. Both revisions of each layout always share a split."
        ),
        "metric": (
            "A full repair passes the active export and sibling checks and cites all five active "
            "records in order. Patch correctness is also scored independently of the route. A pair "
            "passes when both revisions pass."
        ),
        "controls": {
            "untrained": "Empty weights, first displayed link and first patch option on ties.",
            "masked_manifest": (
                "Suppress the selector comparison on manifests in the frozen policy. Both "
                "revisions receive identical visible candidate ranks at the fork."
            ),
            "wrong_route": (
                "Override only the manifest decision to choose a nonmatching revision. "
                "Other choices use the frozen policy."
            ),
            "reference": (
                "Scripted equality at each link and scripted owner and edit from the sibling "
                "and source observations."
            ),
        },
        "training_signatures": sorted(
            set(layout_signature(s) for s, _ in cases(DEFAULT_LAYOUTS, "train"))
        ),
        "runs": runs,
    }
    score = runs[0]["test"]
    browser = dict(
        format=FORMAT,
        generator_version=REVISION_VERSION,
        config=release["config"],
        rows=ROWS,
        modes=MODES,
        members=MEMBERS,
        levels=LEVELS,
        trained={"summary": score["summary"]},
        baseline={"summary": score["policies"]["untrained"]},
        published=score,
        validation=runs[0]["validation"]["summary"],
        checkpoint_sha256=hashlib.sha256(json_line(release).encode()).hexdigest(),
        replay=replay(release, seed),
        fixture=replay_fixture(seed),
        **browser_course(),
    )
    return report, browser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    report, browser = artifacts()
    for name, body in (
        ("benchmarks/revision-v1.json", json.dumps(report, indent=2) + "\n"),
        ("site/revision-data.js", "window.PATCHWORK_REVISION = " + json_line(browser) + ";\n"),
    ):
        path = args.root / name
        if args.check:
            if not path.is_file() or path.read_bytes() != body.encode():
                parser.exit(1, f"Revision study artifact differs: {path}\n")
        else:
            path.write_bytes(body.encode())
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
