"""Reproduce the six-level handler-resolution study and its offline browser workbench."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict

from . import revision_learning as paired
from . import revision_study as browser
from .corpus import json_line
from .registry_env import (
    LEVELS,
    MEMBERS,
    REGISTRY_VERSION,
    RegistryEnv,
    compact_case,
    layout_signature,
)
from .registry_learning import (
    DEFAULT_LAYOUTS,
    FORMAT,
    HANDLERS,
    MODES,
    ROWS,
    SEEDS,
    evaluate,
    fit,
    replay,
)


def course_node(case, member, record, children):
    # Keep the two inputs in their original, separate records. Browser inference
    # forms the interval test after it has selected and opened a registry.
    if record["kind"] == "registry":
        bounds = member["registry_range"] if record["component"] == case["registry"] else record
        preferred = next(i for i, link in enumerate(record["links"]) if link["key"] == "preferred")
        return (-2, bounds["preferred_min"], bounds["preferred_max"], preferred, *children)
    node = browser.course_node(case, member, record, children)
    if record["kind"] == "configuration":
        return (-3, node[0], record["export_schema"], *children)
    return node


def replay_fixture(seed):
    case = compact_case(seed)
    members = {}
    for member, settings in case["members"].items():
        members[member] = {
            **browser.capture_grades(RegistryEnv, seed, member, settings["route"]),
            "registry_range": settings["registry_range"],
        }
    return {
        "seed": seed,
        "registry": case["registry"],
        "records": case["records"],
        "members": members,
    }


def coverage():
    positions = Counter()
    intervals = defaultdict(set)
    classes = {handler: Counter() for handler in HANDLERS}
    for seed in dict.fromkeys(s for s, _ in paired.cases(DEFAULT_LAYOUTS, "test")):
        case = compact_case(seed)
        for m in case["members"].values():
            schema = case["records"][m["route"][2]]["export_schema"]
            low, high = (m["registry_range"][k] for k in ("preferred_min", "preferred_max"))
            if schema < low:
                relation = "below"
            elif schema > high:
                relation = "above"
            elif schema == low:
                relation = "at_min"
            elif schema == high:
                relation = "at_max"
            else:
                relation = "interior"
            positions[relation] += 1
            intervals[low, high].add(m["handler"])
            classes[m["handler"]][m["scope"] + "-" + m["edit"]] += 1
    return {
        "schema_position": dict(positions),
        "distinct_intervals": len(intervals),
        "intervals_seen_with_both_outcomes": sum(len(roles) == 2 for roles in intervals.values()),
        "repair_classes_by_handler": {key: dict(values) for key, values in classes.items()},
    }


def artifacts():
    runs = []
    for seed in SEEDS:
        model = fit(policy_seed=seed)
        runs.append(
            {
                "policy_seed": seed,
                "training": model["training"],
                "validation": evaluate(model, split="validation"),
                "test": evaluate(model),
            }
        )
        if seed == SEEDS[0]:
            release = model
    test = runs[0]["test"]
    example = paired.cases(DEFAULT_LAYOUTS, "test")[0][0]
    report = {
        "format": FORMAT,
        "generator_version": REGISTRY_VERSION,
        "config": release["config"],
        "runtime": {
            "interpreter": "CPython 3.12",
            "device": "CPU",
            "dependencies": "standard library",
        },
        "policy": (
            "A contextual bandit learns to rank link-key matches, then to choose the preferred "
            "or fallback handler from a binary feature computed by comparing the remembered "
            "configuration schema with the registry's inclusive range. This feature is supplied "
            "by the investigator. Its mapping to handler roles and the owner and edit decisions "
            "are learned from terminal rewards. Ties on handler roles select preferred."
        ),
        "protocol": (
            "One pass through the training episodes. Both members stay in one split. Validation "
            "and test use frozen weights. Training routes have at most one three-way choice, "
            "validation routes have two, and test routes have three."
        ),
        "exploration": (
            "Each exploratory episode samples one shared link-key preference. The handler, "
            "destination and edit independently explore available actions. All eight choices "
            "receive the terminal +1 or -1. Greedy evaluation uses mean observed reward."
        ),
        "metric": (
            "A verified repair cites six active records in order and passes target and sibling "
            "checks. Handler correctness counts opening the exact active source. The paired "
            "metric requires both episodes to pass."
        ),
        "controls": {
            "masked_schema": "Withhold the configuration schema from the handler decision.",
            "masked_range": "Withhold the registry bounds from the handler decision.",
            "masked_tie": "Either mask leaves compatibility unknown. The untrained unknown-context "
            "row breaks ties toward preferred. Earlier routing and repair stay trained.",
            "always_preferred": "Force the preferred handler after trained upstream routing.",
            "untrained": "Freeze empty reward counts and use deterministic ties.",
            "reference": (
                "Select matching keys and the eligible handler, then apply the scripted fix."
            ),
        },
        "test_fixture_coverage": coverage(),
        "training_signatures": sorted(
            set(layout_signature(s) for s, _ in paired.cases(DEFAULT_LAYOUTS, "train"))
        ),
        "runs": runs,
    }
    data = dict(
        format=FORMAT,
        generator_version=REGISTRY_VERSION,
        config=release["config"],
        rows=ROWS,
        modes=MODES,
        handlers=HANDLERS,
        members=MEMBERS,
        levels=LEVELS,
        trained={"summary": test["summary"]},
        baseline={"summary": test["policies"]["untrained"]},
        published=test,
        validation=runs[0]["validation"]["summary"],
        checkpoint_sha256=hashlib.sha256(json_line(release).encode()).hexdigest(),
        replay=replay(release, example),
        fixture=replay_fixture(example),
        **browser.browser_course(compact_case, course_node, HANDLERS),
    )
    return report, data


def main():
    return browser.write_artifacts(artifacts, "registry", "PATCHWORK_REGISTRY", __doc__)


if __name__ == "__main__":
    raise SystemExit(main())
