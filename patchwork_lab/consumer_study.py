"""Reproduce the eight-level consumer investigation and its offline browser workbench."""

from __future__ import annotations

import hashlib
from collections import Counter

from . import profile_study as profile
from . import revision_learning as paired
from . import revision_study as browser
from .consumer_env import (
    CONSUMER_VERSION,
    LEVELS,
    MEMBERS,
    ConsumerEnv,
    compact_case,
    layout_signature,
)
from .consumer_learning import DEFAULT_LAYOUTS, FORMAT, MODES, ROWS, SEEDS, evaluate, fit, replay
from .corpus import json_line
from .profile_env import HANDLERS, PROFILES, RULES


def course_case(seed):
    case = compact_case(seed)
    # Reuse the same observable subtree across layouts whose day limits differ.
    # Only transport uses slots. The browser restores each record's exact numeric value.
    values = {r["expected"] for r in case["records"].values() if r["kind"] == "consumer"}
    for member in case["members"].values():
        values.update((member["report"]["expected"], member["consumer_expected"]))
    case["contract_days"] = sorted(values)
    return case


def course_node(case, member, record, children):
    if record["kind"] == "source":
        inherited = next(
            i
            for i, link in enumerate(record["links"])
            if link["effective_rule"] == record["component"]
        )
        return (-6, int(record["operation"] == "max"), inherited, *children)
    if record["kind"] == "consumer":
        expected = (
            member["consumer_expected"]
            if record["component"] == case["consumer_record"]
            else record["expected"]
        )
        return (-1, case["contract_days"].index(expected))
    node = profile.course_node(case, member, record, children)
    if record["kind"] == "export":
        # The target expectation travels from the opening report; consumer nodes carry only
        # their own contract. The policy compares these after the eighth inspection.
        return (-7, node[0], case["contract_days"].index(record["expected"]), *children)
    return node


def replay_fixture(seed):
    case = compact_case(seed)
    return {
        "seed": seed,
        "consumer_record": case["consumer_record"],
        "records": case["records"],
        "members": {
            m: {
                **browser.capture_grades(ConsumerEnv, seed, m, settings["route"]),
                "consumer_expected": settings["consumer_expected"],
            }
            for m, settings in case["members"].items()
        },
    }


def coverage():
    classes = {h: {r: Counter() for r in RULES} for h in HANDLERS}
    positions = Counter()
    for seed in dict.fromkeys(s for s, _ in paired.cases(DEFAULT_LAYOUTS, "test")):
        case = compact_case(seed)
        for member in case["members"].values():
            rule = case["records"][member["route"][6]]
            index = next(
                i
                for i, link in enumerate(rule["links"])
                if link["effective_rule"] == rule["component"]
            )
            positions[str(index)] += 1
            classes[member["handler"]][member["rule"]][member["scope"] + "-" + member["edit"]] += 1
    return {
        "inheriting_consumer_link_positions": positions,
        "repair_classes_by_handler_and_rule": classes,
    }


def artifacts():
    runs, release = profile.frozen_runs(fit, evaluate, SEEDS)
    test = runs[0]["test"]
    example = paired.cases(DEFAULT_LAYOUTS, "test")[0][0]
    report = {
        "format": FORMAT,
        "generator_version": CONSUMER_VERSION,
        "config": release["config"],
        "runtime": {
            "interpreter": "CPython 3.12",
            "device": "CPU",
            "dependencies": "standard library",
        },
        "policy": (
            "A contextual bandit ranks consumer links using an equality feature between each "
            "consumer's effective rule ID and the inspected source ID. It remembers the source "
            "operation and compares the inspected contract expectation with the target's "
            "expectation. Terminal reward trains the link ranking, handler, rule, patch scope "
            "and source edit."
        ),
        "protocol": (
            "Train once on each training episode, then freeze before validation and test. "
            "Split by layout seed and branching pattern with both members of a pair together. "
            "The only changed record value in a pair is the inheriting consumer's expectation."
        ),
        "exploration": (
            "One preference explores candidate comparisons throughout the episode. The handler, "
            "rule, patch scope and edit also explore independently. All ten decisions receive "
            "the terminal reward of +1 or -1."
        ),
        "metric": (
            "Count first inspection of the exact consumer, correct patch scope, complete evidence "
            "and verified repairs separately. Every verified repair must pass the target and all "
            "consumer checks. Score a pair only when both repairs pass."
        ),
        "controls": {
            "masked_contract": (
                "Hide the inspected consumer expectation. The unvisited context breaks ties "
                "toward shared."
            ),
            "masked_relationship": (
                "Hide every effective-rule comparison during consumer selection. Identical "
                "scores select the first displayed link."
            ),
            "always_shared": "Use the frozen investigation and always submit a shared repair.",
            "always_local": "Use the frozen investigation and always submit a local repair.",
            "untrained": "Freeze the empty reward table and resolve ties deterministically.",
            "reference": (
                "Follow the effective rule and use contract equality and source operation "
                "to select the repair."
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
        generator_version=CONSUMER_VERSION,
        config=release["config"],
        rows=ROWS,
        modes=MODES,
        members=MEMBERS,
        levels=LEVELS,
        handlers=HANDLERS,
        rules=RULES,
        profiles=PROFILES,
        consumer_contract=True,
        trained={"summary": test["summary"]},
        baseline={"summary": test["policies"]["untrained"]},
        published=test,
        validation=runs[0]["validation"]["summary"],
        checkpoint_sha256=hashlib.sha256(json_line(release).encode()).hexdigest(),
        replay=replay(release, example),
        fixture=replay_fixture(example),
        **browser.browser_course(course_case, course_node, HANDLERS, RULES, consumer_contract=True),
    )
    return report, data


def main():
    return browser.write_artifacts(artifacts, "consumer", "PATCHWORK_CONSUMER", __doc__)


if __name__ == "__main__":
    raise SystemExit(main())
