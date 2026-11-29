"""Trace a retention rule to its inheriting consumer before choosing a repair destination."""

from __future__ import annotations

import hashlib
import random
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache

from .environment import JsonObject
from .profile_env import HANDLERS as HANDLERS
from .profile_env import LEVELS as PROFILE_LEVELS
from .profile_env import MEMBERS as MEMBERS
from .profile_env import PROFILES as PROFILES
from .profile_env import RULES as RULES
from .profile_env import _layout as profile_layout
from .profile_env import layout_signature as profile_signature
from .registry_env import RegistryEnv
from .scenarios import _Policy

CONSUMER_VERSION = "patchwork-consumer-1"
LEVELS = (*PROFILE_LEVELS, "consumer")
BUDGET = 10


def layout_signature(seed: int) -> tuple[int, ...]:
    return (*profile_signature(seed), 2)


def _source(policy: _Policy, fallback: int) -> str:
    return (
        "def apply_policy(sample):\n"
        f"    cap = {policy.operation}({fallback}, {policy.argument})\n"
        '    return min(sample["requested_days"], cap)\n'
    )


def _effective_cap(policy: _Policy, fallback: int) -> int:
    bound = min if policy.operation == "min" else max
    return bound(fallback, policy.argument)


@dataclass
class _ConsumerLayout:
    report: JsonObject
    records: dict[str, JsonObject]
    route: list[str]
    handler: str
    rule: str
    expected: dict[str, int]

    def read(self, component: str, member: str) -> JsonObject:
        record = self.records[component]
        if component == self.route[-1]:
            return {**record, "expected": self.expected[member]}
        return record

    def grade(self, member: str, component: str, edit: str) -> JsonObject:
        candidates = self.records[self.route[3]]["candidates"]
        if component not in candidates.values():
            raise ValueError("Choose a shared or local destination from the active binding.")
        if edit not in ("threshold", "bound"):
            raise ValueError("Choose the threshold or bound edit.")
        scope = "shared" if component == candidates["shared"] else "local"
        source = self.records[self.route[6]]
        desired = self.report["expected"]
        fallback = source["fallback_cap"]
        before = _Policy(source["operation"], source["threshold"])
        after = (
            _Policy(before.operation, desired)
            if edit == "threshold"
            else _Policy("min", before.argument)
        )
        original_cap, edited_cap = _effective_cap(before, fallback), _effective_cap(after, fallback)
        # The target and the declared inheritor both use the very same source
        # before the patch. A local patch creates an override only for the target.
        checks = [(self.report["component"], desired, original_cap, True)]
        for link in source["links"]:
            consumer = self.read(link["component"], member)
            inherits = link["effective_rule"] == source["component"]
            old_cap = original_cap if inherits else consumer["override_cap"]
            checks.append(
                (
                    consumer["consumer"],
                    consumer["expected"],
                    old_cap,
                    inherits and scope == "shared",
                )
            )
        outcomes = []
        scope_correct = True
        request = self.records[self.route[-1]]["requested_days"]
        for name, contract, old_cap, affected in checks:
            next_cap = edited_cap if affected else old_cap
            scope_correct &= (desired if affected else old_cap) == contract
            probes = sorted(
                {0, contract - 1, contract, contract + 1, desired, fallback, request, 366}
            )
            failures = sum(min(days, next_cap) != min(days, contract) for days in probes)
            outcomes.append(
                {
                    "component": name,
                    "expected": min(request, contract),
                    "before": min(request, old_cap),
                    "after": min(request, next_cap),
                    "was_healthy": old_cap == contract,
                    "passed": failures == 0,
                    "checks": len(probes),
                    "failures": failures,
                }
            )
        focal, *siblings = outcomes
        return {
            "component": component,
            "scope": scope,
            "edit": edit,
            "source_before": _source(before, fallback),
            "destination_before": _source(before, fallback) if scope == "shared" else None,
            "source_after": _source(after, fallback),
            "scope_correct": scope_correct,
            "edit_correct": edited_cap == desired,
            "target_passed": focal["passed"],
            "healthy_siblings": sum(r["was_healthy"] for r in siblings),
            "sibling_regressions": sum(r["was_healthy"] and not r["passed"] for r in siblings),
            "siblings": len(siblings),
            "siblings_passed": sum(r["passed"] for r in siblings),
            "outcomes": outcomes,
            "checks": sum(r["checks"] for r in outcomes),
            "failures": sum(r["failures"] for r in outcomes),
        }


@lru_cache(maxsize=12)
def _layout(seed: int) -> _ConsumerLayout:
    original = profile_layout(seed)
    rng = random.Random(hashlib.sha256(f"{CONSUMER_VERSION}/{seed}".encode()).digest())
    fixed = rng.choice(MEMBERS)
    prefix, rule = original.route(fixed)
    small, large = original.report["expected"], original.report["actual"]
    records = {}
    # Consumer records occupy a new range. A local rule must look like any
    # other policy source: its spelling cannot reveal the inheritance decision.
    numbers = iter(rng.sample(range(2**32, 2**34), 3 * len(original.leaves)))
    rule_ids = set(original.leaves)
    for component in original.records:
        row = original.read(component, fixed)
        if row["kind"] == "binding":
            record = dict(row)
            del record["sibling"], record["sibling_expected"]
            record["summary"] = (
                "The binding identifies the shared module and the target override slot."
            )
            records[component] = record
        elif row["kind"] != "source":
            records[component] = row
        else:
            trace = original.leaves[component]
            links = []
            request = trace.layout.request
            local_number = 2**31 + next(numbers) % 2**31
            local_rule = f"record-{local_number:08x}"
            while local_rule in rule_ids:
                local_rule = f"record-{rng.randrange(2**31, 2**32):08x}"
            rule_ids.add(local_rule)
            for effective in (component, local_rule):
                number = next(numbers)
                consumer = f"consumer-{number:x}"
                contract = f"record-{number:x}"
                cap = rng.choice((small, large))
                links.append({"key": consumer, "component": contract, "effective_rule": effective})
                records[contract] = {
                    "component": contract,
                    "kind": "consumer",
                    "selector": None,
                    "selector_name": None,
                    "links": [],
                    "consumer": consumer,
                    "effective_rule": effective,
                    "requested_days": request,
                    "expected": cap,
                    "summary": "This contract caps each request at the declared expectation.",
                }
                if effective != component:
                    records[contract]["override_cap"] = cap
            rng.shuffle(links)
            records[component] = {
                **row,
                "links": links,
                "source": _source(trace.broken, large),
                "fallback_cap": large,
                "summary": "The rule lists all other consumers and their effective rule IDs.",
            }
    source = records[prefix[-1]]
    inheritor = next(
        link["component"]
        for link in source["links"]
        if link["effective_rule"] == source["component"]
    )
    caps = [small, large]
    rng.shuffle(caps)
    expected = dict(zip(MEMBERS, caps, strict=True))
    records[inheritor]["expected"] = expected[MEMBERS[0]]
    report = {**original.report, "version": CONSUMER_VERSION, "investigation_levels": len(LEVELS)}
    return _ConsumerLayout(report, records, [*prefix, inheritor], original.handler, rule, expected)


def compact_case(seed: int) -> JsonObject:
    """Serialize member-specific contract values separately from the shared record graph."""
    layout = _layout(seed)
    route = layout.route
    source = layout.records[route[6]]
    candidates = layout.records[route[3]]["candidates"]
    members = {}
    for member in MEMBERS:
        expected = layout.expected[member]
        members[member] = {
            "report": layout.report,
            "route": route,
            "handler": layout.handler,
            "rule": layout.rule,
            "profile_fields": layout.records[route[5]]["profile_fields"],
            "consumer_expected": expected,
            "scope": "shared" if expected == layout.report["expected"] else "local",
            "edit": "threshold" if source["operation"] == "min" else "bound",
            "grade_table": {
                scope: {
                    edit: layout.grade(member, component, edit) for edit in ("threshold", "bound")
                }
                for scope, component in candidates.items()
            },
        }
    return deepcopy(
        {
            "layout_signature": list(layout_signature(seed)),
            "registry": route[4],
            "handler_record": route[5],
            "consumer_record": route[7],
            "records": layout.records,
            "members": members,
        }
    )


class ConsumerEnv(RegistryEnv):
    """Inspect the rule and its dependent contract, then grade both patch destinations."""

    _load_layout = staticmethod(_layout)
    _levels = LEVELS
    _level_count = "eight"

    def __init__(self, *, budget: int = BUDGET):
        super().__init__(budget=budget)

    def _active_records(self):
        layout = self._layout
        assert layout is not None
        route = layout.route
        return route, {
            "active_handler": layout.handler,
            "active_registry": route[4],
            "active_handler_record": route[5],
            "active_rule": layout.rule,
            "active_consumer": route[7],
        }

    def _repair_grade(self, route, component, edit):
        return self._layout.grade(self._member, component, edit)

    def _grade(self, component: str, edit: str, evidence: list[str]) -> JsonObject:
        grade = super()._grade(component, edit, evidence)
        grade.update(
            rule_first_correct=grade["first_choice_correct"][6],
            rule_cited=grade["level_evidence"][6],
            consumer_first_correct=grade["first_choice_correct"][7],
            consumer_cited=grade["level_evidence"][7],
        )
        return grade
