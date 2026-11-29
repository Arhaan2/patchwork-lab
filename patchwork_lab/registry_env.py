"""Resolve a synthetic export's preferred or fallback handler and repair its active policy."""

from __future__ import annotations

import hashlib
import random
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache

from .environment import JsonObject
from .revision_env import MEMBERS, RevisionEnv
from .revision_env import _layout as revision_layout
from .revision_env import layout_signature as revision_signature
from .scenarios import _render
from .trace_env import _generate, _TraceCase

REGISTRY_VERSION = "patchwork-registry-1"
LEVELS = ("manifest", "revision", "configuration", "binding", "registry", "source")
BUDGET = 8
HANDLERS = ("preferred", "fallback")


def layout_signature(seed: int) -> tuple[int, ...]:
    return (*revision_signature(seed), len(HANDLERS))


def _ranges(schema: int, rng: random.Random) -> tuple[dict, dict]:
    """Inclusive compatible and incompatible ranges differing at one endpoint."""
    near = rng.randrange(3)
    miss = rng.randint(1, 2)
    far = rng.randint(2, 5)
    if rng.randrange(2):
        return (
            {"preferred_min": schema - far, "preferred_max": schema + near},
            {"preferred_min": schema - far, "preferred_max": schema - miss},
        )
    return (
        {"preferred_min": schema - near, "preferred_max": schema + far},
        {"preferred_min": schema + miss, "preferred_max": schema + far},
    )


@dataclass
class _RegistryLayout:
    report: JsonObject
    records: dict[str, JsonObject]
    leaves: dict[str, _TraceCase]
    prefix: list[str]
    ranges: dict[str, dict[str, int]]

    def read(self, component: str, member: str) -> JsonObject:
        record = self.records[component]
        if component == self.prefix[-1]:
            return {**record, **self.ranges[member]}
        return record

    def route(self, member: str) -> tuple[list[str], str]:
        registry = self.read(self.prefix[-1], member)
        schema = self.records[self.prefix[2]]["export_schema"]
        eligible = registry["preferred_min"] <= schema <= registry["preferred_max"]
        handler = "preferred" if eligible else "fallback"
        link = next(link for link in registry["links"] if link["key"] == handler)
        return [*self.prefix, link["component"]], handler


@lru_cache(maxsize=32)
def _layout(seed: int) -> _RegistryLayout:
    original = revision_layout(seed)
    rng = random.Random(hashlib.sha256(f"{REGISTRY_VERSION}/{seed}".encode()).digest())
    fixed = rng.choice(MEMBERS)
    prefix = original.route(fixed)
    records = {}
    leaves = {}
    cases = {
        (scope, edit): _generate(seed, f"{scope}-{edit}")
        for scope in ("shared", "local")
        for edit in ("bound", "threshold")
    }
    # Original IDs occupy the lower 30 bits. Sample disjoint opaque IDs for handler snapshots.
    numbers = iter(rng.sample(range(2**30, 2**31), 2 * len(original.leaves)))
    schemas = {
        key: rng.randint(6, 14)
        for key, row in original.records.items()
        if row["kind"] == "configuration"
    }
    registries = {}
    for config, schema in schemas.items():
        # All bindings and registries below a configuration concern its export schema.
        for binding in original.records[config]["links"]:
            for ref in original.records[binding["component"]]["links"]:
                registries[ref["component"]] = _ranges(schema, rng)

    for component in original.records:
        row = original.read(component, fixed)
        if row["kind"] == "configuration":
            records[component] = {**row, "export_schema": schemas[component]}
        elif row["kind"] == "binding":
            records[component] = {
                **row,
                "selector_name": "registry_id",
                "selector": row["selector"].replace("source-", "registry-", 1),
                "links": [
                    {**link, "key": link["key"].replace("source-", "registry-", 1)}
                    for link in row["links"]
                ],
            }
        elif row["kind"] != "source":
            records[component] = row
        else:
            initial = original.leaves[component]
            scope = "local" if initial.local_override else "shared"
            # Which handler implements which defect is independent of its eligibility.
            edits = ["bound", "threshold"]
            rng.shuffle(edits)
            links = []
            for role, edit in zip(HANDLERS, edits, strict=True):
                case = cases[scope, edit]
                source_id = f"record-{next(numbers):08x}"
                leaves[source_id] = case
                records[source_id] = {
                    "kind": "source",
                    "component": source_id,
                    "selector_name": None,
                    "selector": None,
                    "links": [],
                    "source": _render("retention", case.broken),
                    "operation": case.broken.operation,
                    "threshold": case.broken.argument,
                    "summary": "This handler implements the export retention function.",
                }
                links.append({"key": role, "component": source_id})
            rng.shuffle(links)
            records[component] = {
                "kind": "registry",
                "component": component,
                "links": links,
                "selector_name": None,
                "selector": None,
                **rng.choice(registries[component]),
                "summary": "Use the preferred handler when the export schema is within its "
                "inclusive supported range. Otherwise use the fallback handler.",
            }
    ranges = list(registries[prefix[-1]])
    rng.shuffle(ranges)
    overrides = dict(zip(MEMBERS, ranges, strict=True))
    records[prefix[-1]].update(overrides[MEMBERS[0]])
    report = {
        **original.report,
        "version": REGISTRY_VERSION,
        "investigation_levels": len(LEVELS),
        "source_snapshots": len(leaves),
    }
    return _RegistryLayout(report, records, leaves, prefix, overrides)


def _compact_repairs(case: _TraceCase, candidates: dict[str, str]) -> JsonObject:
    grades = {}
    for scope, component in candidates.items():
        grades[scope] = {}
        for edit in ("threshold", "bound"):
            grade = case.grade(component, edit, [])
            for key in ("passed", "summary", "evidence", "evidence_complete"):
                del grade[key]
            grades[scope][edit] = grade
    return {
        "scope": "local" if case.local_override else "shared",
        "edit": "bound" if case.broken.operation == "max" else "threshold",
        "grade_table": grades,
    }


def compact_case(seed: int) -> JsonObject:
    """Export the public records plus isolated grader data for the browser simulator."""
    layout = _layout(seed)
    members = {}
    for member in MEMBERS:
        route, handler = layout.route(member)
        case = layout.leaves[route[-1]]
        members[member] = {
            "report": layout.report,
            "registry_range": layout.ranges[member],
            "route": route,
            "handler": handler,
            **_compact_repairs(case, layout.records[route[3]]["candidates"]),
        }
    return deepcopy(
        {
            "layout_signature": list(layout_signature(seed)),
            "registry": layout.prefix[-1],
            "records": layout.records,
            "members": members,
        }
    )


class RegistryEnv(RevisionEnv):
    """Inspect discovered public records and submit a repair with six ordered citations."""

    _load_layout = staticmethod(_layout)
    _levels = LEVELS
    _level_count = "six"

    def __init__(self, *, budget: int = BUDGET):
        super().__init__(budget=budget)

    def reset(self, seed: int, member: str = MEMBERS[0]) -> tuple[JsonObject, JsonObject]:
        if member not in MEMBERS:
            raise ValueError("Choose member a or b.")
        if type(seed) is not int or not -(2**63) <= seed < 2**63:
            raise ValueError("Seed must be a signed 64-bit integer.")
        self._layout = self._load_layout(seed)
        self._member = member
        self._visible = {ref["component"] for ref in self._layout.report["links"]}
        self._inspected.clear()
        self._first.clear()
        self._steps = 0
        self._ended = self._success = False
        return self._observation("report", self._layout.report), self._info()

    def _active_records(self):
        layout = self._layout
        assert layout is not None
        route, handler = layout.route(self._member)
        return route, {"active_handler": handler, "active_registry": route[4]}

    def _repair_grade(self, route, component, edit):
        layout = self._layout
        assert layout is not None
        return layout.leaves[route[-1]].grade(component, edit, [])

    def _grade(self, component: str, edit: str, evidence: list[str]) -> JsonObject:
        route, details = self._active_records()
        grade = self._repair_grade(route, component, edit)
        active = [key in evidence for key in route]
        complete = [key for key in evidence if key in route] == route
        first = [self._first.get(level) for level in self._levels]
        correct = [choice == key for choice, key in zip(first, route, strict=True)]
        grade.update(
            active_route=route,
            **details,
            active_source=route[self._levels.index("source")],
            handler_first_correct=correct[5],
            handler_cited=active[5],
            first_choices=first,
            first_choice_correct=correct,
            first_wrong_level=next(
                (k for k, ok in zip(self._levels, correct, strict=True) if not ok), None
            ),
            level_evidence=active,
            evidence=list(evidence),
            evidence_complete=complete,
            passed=grade["failures"] == 0 and complete,
            summary=f"The {edit} edit on the {grade['scope']} policy failed {grade['failures']} "
            f"behavioral checks. The submission cites {sum(active)} of {self._level_count} "
            "active records " + ("in order." if complete else "without a complete ordered route."),
        )
        return grade
