"""Reproduce the seven-level profile-rule study and its offline browser workbench."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict

from . import revision_learning as paired
from . import revision_study as browser
from .corpus import json_line
from .profile_env import (
    HANDLERS,
    LEVELS,
    MEMBERS,
    PROFILE_VERSION,
    PROFILES,
    RULES,
    ProfileEnv,
    compact_case,
    layout_signature,
)
from .profile_learning import DEFAULT_LAYOUTS, FORMAT, MODES, ROWS, SEEDS, evaluate, fit, replay


def course_node(case, member, record, children):
    # Intern observable subtrees while keeping the manifest profile and the field
    # table on different nodes. No active-rule label enters a course node.
    kind = record["kind"]
    if kind == "handler":
        fields = (
            member["profile_fields"]
            if record["component"] == case["handler_record"]
            else record["profile_fields"]
        )
        retention = {row["profile"] for row in fields if row["field"] == "retention"}
        entries = tuple(
            -1 if key == "default" else 2 * PROFILES.index(key) + int(key in retention)
            for key in (link["key"] for link in record["links"])
        )
        return (-5, entries, *children)
    if kind == "registry":
        preferred = next(i for i, link in enumerate(record["links"]) if link["key"] == "preferred")
        return (-2, record["preferred_min"], record["preferred_max"], preferred, *children)
    node = browser.course_node(case, member, record, children)
    if kind == "manifest":
        return (-4, node[0], PROFILES.index(record["export_profile"]), *children)
    if kind == "configuration":
        return (-3, node[0], record["export_schema"], *children)
    return node


def replay_fixture(seed):
    case = compact_case(seed)
    return {
        "seed": seed,
        "handler_record": case["handler_record"],
        "records": case["records"],
        "members": {
            member: {
                **browser.capture_grades(ProfileEnv, seed, member, settings["route"]),
                "profile_fields": settings["profile_fields"],
            }
            for member, settings in case["members"].items()
        },
    }


def coverage():
    classes = {h: {r: Counter() for r in RULES} for h in HANDLERS}
    profiles = Counter()
    tables = defaultdict(lambda: defaultdict(set))
    # Keep display order in the key: these are exact repeated visible field tables.
    for seed in dict.fromkeys(s for s, _ in paired.cases(DEFAULT_LAYOUTS, "test")):
        case = compact_case(seed)
        for member in case["members"].values():
            profile = case["records"][member["route"][0]]["export_profile"]
            rule = member["rule"]
            profiles[profile] += 1
            classes[member["handler"]][rule][member["scope"] + "-" + member["edit"]] += 1
            table = tuple((row["profile"], row["field"]) for row in member["profile_fields"])
            tables[table][rule].add(profile)
    opposite = sum(
        any(a != b for a in roles.get("profile", ()) for b in roles.get("default", ()))
        for roles in tables.values()
    )
    return {
        "episodes_by_export_profile": dict(profiles),
        "distinct_ordered_field_tables": len(tables),
        "tables_reused_with_different_profiles_and_opposite_rules": opposite,
        "repair_classes_by_handler_and_rule": classes,
    }


def frozen_runs(fit_policy, evaluate_policy, seeds):
    runs = []
    for seed in seeds:
        model = fit_policy(policy_seed=seed)
        runs.append(
            {
                "policy_seed": seed,
                "training": model["training"],
                "validation": evaluate_policy(model, split="validation"),
                "test": evaluate_policy(model),
            }
        )
        if seed == seeds[0]:
            release = model
    return runs, release


def artifacts():
    runs, release = frozen_runs(fit, evaluate, SEEDS)
    example = paired.cases(DEFAULT_LAYOUTS, "test")[0][0]
    test = runs[0]["test"]
    report = {
        "format": FORMAT,
        "generator_version": PROFILE_VERSION,
        "config": release["config"],
        "runtime": {
            "interpreter": "CPython 3.12",
            "device": "CPU",
            "dependencies": "standard library",
        },
        "policy": (
            "One contextual bandit ranks observed link-key matches and chooses a handler, rule, "
            "repair scope and edit. The investigator computes schema compatibility and exact "
            "(remembered export profile, retention field) membership from public records. "
            "The mapping from each computed feature to a role is learned from terminal rewards. "
            "Selecting the profile role resolves the link bearing the remembered name."
        ),
        "protocol": (
            "Train on each training episode once. Both members of each layout stay together. "
            "Freeze before validation and testing on unseen layout seeds and branching patterns. "
            "Count seven active record citations in order and verify the target and its siblings."
        ),
        "exploration": (
            "Exploration samples one shared link-key preference for the episode and independently "
            "explores the handler, rule, scope and edit. All nine choices receive terminal +1/-1. "
            "Greedy evaluation uses the largest mean reward and deterministic ties."
        ),
        "metric": (
            "Rule correctness requires choosing the exact active definition on the first "
            "inspection at level seven. A verified repair also requires ordered evidence and "
            "passing behavioral checks. A pair passes only when both members pass."
        ),
        "controls": {
            "masked_profile": "Withhold the manifest profile from lookup and link selection.",
            "masked_fields": "Withhold the handler field table at the rule decision.",
            "unknown": (
                "Either mask selects an unvisited context. The initial reward tie selects the "
                "handler default. If a checkpoint chooses profile without memory, select the "
                "first displayed non-default link."
            ),
            "always_default": "Always choose the handler default after trained upstream routing.",
            "untrained": "Freeze the initial empty reward counts.",
            "reference": (
                "Choose matching keys, the compatible handler and the governing definition. "
                "Choose the repair from the sibling contract and the source operation."
            ),
        },
        "test_fixture_coverage": coverage(),
        "training_signatures": sorted(
            {layout_signature(s) for s, _ in paired.cases(DEFAULT_LAYOUTS, "train")}
        ),
        "runs": runs,
    }
    data = dict(
        format=FORMAT,
        generator_version=PROFILE_VERSION,
        config=release["config"],
        rows=ROWS,
        modes=MODES,
        members=MEMBERS,
        levels=LEVELS,
        handlers=HANDLERS,
        rules=RULES,
        profiles=PROFILES,
        trained={"summary": test["summary"]},
        baseline={"summary": test["policies"]["untrained"]},
        published=test,
        validation=runs[0]["validation"]["summary"],
        checkpoint_sha256=hashlib.sha256(json_line(release).encode()).hexdigest(),
        replay=replay(release, example),
        fixture=replay_fixture(example),
        **browser.browser_course(compact_case, course_node, HANDLERS, RULES),
    )
    return report, data


def main():
    return browser.write_artifacts(artifacts, "profile", "PATCHWORK_PROFILE", __doc__)


if __name__ == "__main__":
    raise SystemExit(main())
