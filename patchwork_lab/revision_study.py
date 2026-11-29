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


def course_node(case, episode, record, children):
    if not children:
        return (-1, int(record["operation"] == "max"))
    selector = (
        episode["manifest_selector"]
        if record["component"] == case.get("manifest")
        else record["selector"]
    )
    match = next(i for i, link in enumerate(record["links"]) if link["key"] == selector)
    # The binding feature compares two previously visible contract values.
    owner = (
        int(record["sibling_expected"] != episode["report"]["expected"])
        if "sibling_expected" in record
        else -1
    )
    return (match, owner, *children)


def browser_course(
    get_case=compact_case, make_node=course_node, handlers=(), rules=(), *, consumer_contract=False
):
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

        def visit(record):
            children = [visit(case["records"][link["component"]]) for link in record["links"]]
            node = make_node(case, episode, record, children)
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
                        *(
                            (grade["siblings"], grade["siblings_passed"])
                            if consumer_contract
                            else ()
                        ),
                    )
                )
        return (
            visit(episode["report"]),
            MEMBERS.index(member),
            intern(tuple(matrix), grades, grade_ids),
            SCOPES.index(episode["scope"]) * 2 + EDITS.index(episode["edit"]),
            *((handlers.index(episode["handler"]),) if handlers else ()),
            *((rules.index(episode["rule"]),) if rules else ()),
            *((case["contract_days"],) if consumer_contract else ()),
        )

    dataset = {}
    for split in ("train", "test"):
        rows = []
        for seed, pair in groupby(cases(DEFAULT_LAYOUTS, split), key=lambda x: x[0]):
            case = get_case(seed)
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
    for member in MEMBERS:
        data = case["members"][member]
        fixture["members"][member] = {
            **capture_grades(RevisionEnv, seed, member, data["route"]),
            "selector": data["manifest_selector"],
        }
    return fixture


def capture_grades(env_type, seed, member, route):
    """Capture every active-prefix length and proposed patch through the real grader.

    After a divergence a tree never rejoins the active route. The viewer restores the
    visited IDs for the two trajectory-specific fields when replaying a frozen policy.
    """
    options = []
    for prefix in range(len(route) + 1):
        patches = []
        for scope in SCOPES:
            for edit in EDITS:
                env = env_type()
                initial, _ = env.reset(seed, member)
                record, evidence = initial["data"], []
                for level, active in enumerate(route):
                    if "candidates" in record:
                        destination = record["candidates"][scope]
                    links = record["links"]
                    if level < prefix:
                        component = active
                    elif level == prefix:
                        component = next(
                            ref["component"] for ref in links if ref["component"] != active
                        )
                    else:
                        component = links[0]["component"]
                    evidence.append(component)
                    obs, *_ = env.step({"type": "inspect", "component": component})
                    record = obs["data"]
                verdict, *_ = env.step(
                    {"type": "submit", "component": destination, "edit": edit, "evidence": evidence}
                )
                grade = verdict["data"]
                del grade["evidence"], grade["first_choices"]
                patches.append(grade)
        options.append(patches)
    return {"initial": initial, "grades": options}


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


def write_artifacts(build, name, variable, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    report, browser = build()
    for filename, body in (
        (f"benchmarks/{name}-v1.json", json.dumps(report, indent=2) + "\n"),
        (f"site/{name}-data.js", f"window.{variable} = " + json_line(browser) + ";\n"),
    ):
        path = args.root / filename
        if args.check:
            if not path.is_file() or path.read_bytes() != body.encode():
                parser.exit(1, f"Study artifact differs: {path}\n")
        else:
            path.write_bytes(body.encode())
        print(path)
    return 0


def main():
    return write_artifacts(artifacts, "revision", "PATCHWORK_REVISION", __doc__)


if __name__ == "__main__":
    raise SystemExit(main())
