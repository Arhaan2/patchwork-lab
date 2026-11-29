"""Trace a synthetic export through its handler to the effective retention rule."""

from __future__ import annotations

import hashlib
import random
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache

from .environment import JsonObject
from .registry_env import HANDLERS as HANDLERS
from .registry_env import RegistryEnv, _compact_repairs
from .registry_env import _layout as registry_layout
from .registry_env import layout_signature as registry_signature
from .revision_env import MEMBERS
from .scenarios import _render
from .trace_env import _generate, _TraceCase

PROFILE_VERSION = "patchwork-profile-1"
PROFILES = ("archive", "preview", "delivery")
RULES = ("profile", "default")
LEVELS = ("manifest", "revision", "configuration", "binding", "registry", "handler", "source")
BUDGET = 9


def layout_signature(seed: int) -> tuple[int, ...]:
    return (*registry_signature(seed), len(PROFILES) + 1)


@dataclass
class _ProfileLayout:
    report: JsonObject
    records: dict[str, JsonObject]
    leaves: dict[str, _TraceCase]
    prefix: list[str]
    handler: str
    fields: dict[str, list[dict[str, str]]]

    def read(self, component: str, member: str) -> JsonObject:
        record = self.records[component]
        if component == self.prefix[-1]:
            return {**record, "profile_fields": self.fields[member]}
        return record

    def route(self, member: str) -> tuple[list[str], str]:
        profile = self.records[self.prefix[0]]["export_profile"]
        handler = self.read(self.prefix[-1], member)
        override = {"profile": profile, "field": "retention"} in handler["profile_fields"]
        key = profile if override else "default"
        source = next(link["component"] for link in handler["links"] if link["key"] == key)
        return [*self.prefix, source], "profile" if override else "default"


@lru_cache(maxsize=32)
def _layout(seed: int) -> _ProfileLayout:
    original = registry_layout(seed)
    rng = random.Random(hashlib.sha256(f"{PROFILE_VERSION}/{seed}".encode()).digest())
    fixed = rng.choice(MEMBERS)
    prefix, handler = original.route(fixed)
    manifests = {
        key: rng.choice(PROFILES)
        for key, row in original.records.items()
        if row["kind"] == "manifest"
    }
    run_profile = manifests[prefix[0]]
    # Registry records occupy the lower 31 bits. Each candidate definition is an
    # independent snapshot, including candidates that this run will never read.
    keys = (*PROFILES, "default")
    count = len(keys) * len(original.leaves)
    numbers = iter(rng.sample(range(2**31, 2**32), count))
    cases = {
        (scope, edit): _generate(seed, f"{scope}-{edit}")
        for scope in ("shared", "local")
        for edit in ("bound", "threshold")
    }
    records = {}
    leaves = {}
    for component in original.records:
        row = original.read(component, fixed)
        if component in manifests:
            records[component] = {**row, "export_profile": manifests[component]}
        elif row["kind"] != "source":
            records[component] = row
        else:
            initial = original.leaves[component]
            scope = "local" if initial.local_override else "shared"
            # The run profile and the default always present different edits.
            # Their assignment is opaque until the actual source is inspected.
            edits = ["threshold", "bound"]
            rng.shuffle(edits)
            assignments = {key: rng.choice(edits) for key in PROFILES}
            assignments.update({run_profile: edits[0], "default": edits[1]})
            links = []
            for key in keys:
                case = cases[scope, assignments[key]]
                source = f"record-{next(numbers):08x}"
                leaves[source] = case
                records[source] = {
                    "kind": "source",
                    "component": source,
                    "selector_name": None,
                    "selector": None,
                    "links": [],
                    "source": _render("retention", case.broken),
                    "operation": case.broken.operation,
                    "threshold": case.broken.argument,
                    "summary": "This rule definition contains the retention function.",
                }
                links.append({"key": key, "component": source})
            rng.shuffle(links)
            fields = [
                {"profile": name, "field": rng.choice(("retention", "compression"))}
                for name in PROFILES
            ]
            # A valid retention field for another profile makes lookup by field
            # alone ambiguous. Row and link orders are shuffled independently.
            other = rng.choice([entry for entry in fields if entry["profile"] != run_profile])
            other["field"] = "retention"
            rng.shuffle(fields)
            records[component] = {
                "kind": "handler",
                "component": component,
                "selector_name": None,
                "selector": None,
                "profile_fields": fields,
                "links": links,
                "summary": "Use the profile rule when this export's profile declares retention. "
                "Otherwise use the handler default.",
            }
    original_fields = records[prefix[-1]]["profile_fields"]
    alternate = [
        {**entry, "field": "retention" if entry["field"] == "compression" else "compression"}
        if entry["profile"] == run_profile
        else entry
        for entry in original_fields
    ]
    fields = dict(zip(MEMBERS, (original_fields, alternate), strict=True))
    report = {
        **original.report,
        "version": PROFILE_VERSION,
        "investigation_levels": len(LEVELS),
        "source_snapshots": len(leaves),
    }
    return _ProfileLayout(report, records, leaves, prefix, handler, fields)


def compact_case(seed: int) -> JsonObject:
    """Bundle both members for the browser, keeping grade tables outside public records."""
    layout = _layout(seed)
    members = {}
    for member in MEMBERS:
        route, rule = layout.route(member)
        members[member] = {
            "report": layout.report,
            "profile_fields": layout.fields[member],
            "route": route,
            "handler": layout.handler,
            "rule": rule,
            **_compact_repairs(layout.leaves[route[-1]], layout.records[route[3]]["candidates"]),
        }
    return deepcopy(
        {
            "layout_signature": list(layout_signature(seed)),
            "registry": layout.prefix[4],
            "handler_record": layout.prefix[5],
            "records": layout.records,
            "members": members,
        }
    )


class ProfileEnv(RegistryEnv):
    """Require ordered evidence from the seven records that governed this export."""

    _load_layout = staticmethod(_layout)
    _levels = LEVELS
    _level_count = "seven"

    def __init__(self, *, budget: int = BUDGET):
        super().__init__(budget=budget)

    def _active_records(self):
        layout = self._layout
        assert layout is not None
        route, rule = layout.route(self._member)
        return route, {
            "active_handler": layout.handler,
            "active_registry": route[4],
            "active_handler_record": route[5],
            "active_rule": rule,
        }

    def _grade(self, component: str, edit: str, evidence: list[str]) -> JsonObject:
        grade = super()._grade(component, edit, evidence)
        grade["rule_first_correct"] = grade["first_choice_correct"][-1]
        grade["rule_cited"] = grade["level_evidence"][-1]
        return grade
