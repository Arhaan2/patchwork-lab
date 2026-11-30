"""Investigate the active revision of a synthetic export and repair its retention policy."""

from __future__ import annotations

import hashlib
import random
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache

from .corpus import specifications
from .environment import JsonObject, Step, _fields, _string
from .scenarios import _render
from .trace_env import _generate, _TraceCase

REVISION_VERSION = "patchwork-revision-1"
MEMBERS = ("a", "b")
LEVELS = ("manifest", "revision", "configuration", "binding", "source")
BUDGET = 7
_SELECTORS = ("run_id", "active_revision", "configuration_id", "binding_id", "source_id")
_KEY_NAMES = ("run", "revision", "config", "binding", "source")
_SCOPES = ("shared", "local")
_EDITS = ("threshold", "bound")


def _rng(seed: int, domain: str) -> random.Random:
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("Seed must be a signed 64-bit integer.")
    return random.Random(hashlib.sha256(f"{REVISION_VERSION}/{domain}/{seed}".encode()).digest())


def layout_signature(seed: int) -> tuple[int, ...]:
    """Candidate counts from opening to binding, with disjoint shapes for each split."""
    rng = _rng(seed, "fanout")
    # Use the corpus's established positive-seed partition for this independent fixture.
    split = next(specifications(start=seed % 2**63, count=1))["split"]
    triples = {"train": rng.randrange(2), "validation": 2, "test": 3}[split]
    # The paired manifest always advertises exactly two exporter revisions.
    wide = rng.sample([0, 2, 3, 4], triples)
    return tuple(3 if i in wide else 2 for i in range(len(LEVELS)))


@dataclass
class _Layout:
    report: JsonObject
    records: dict[str, JsonObject]
    manifest: str
    selectors: dict[str, str]
    leaves: dict[str, _TraceCase]

    def read(self, component: str, member: str) -> JsonObject:
        record = self.records[component]
        if component == self.manifest:
            return {**record, "selector": self.selectors[member]}
        return record

    def route(self, member: str) -> list[str]:
        path = []
        record = self.report
        while record["links"]:
            child = next(link for link in record["links"] if link["key"] == record["selector"])
            path.append(child["component"])
            record = self.read(child["component"], member)
        return path


@lru_cache(maxsize=32)
def _layout(seed: int) -> _Layout:
    widths = layout_signature(seed)
    rng = _rng(seed, "records")
    # Unique opaque identifiers are unrelated to selection or repair correctness.
    numbers = iter(rng.sample(range(2**30), 1024))
    cases = {
        (s, e): _generate(seed, f"{scope}-{edit}")
        for s, scope in enumerate(_SCOPES)
        for e, edit in enumerate(_EDITS)
    }
    records: dict[str, JsonObject] = {}
    leaves: dict[str, _TraceCase] = {}

    def attach(record: JsonObject, level: int, scope: int, edit: int) -> None:
        links = []
        for i in range(widths[level]):
            # Alternatives have coherent versioned records and a different repair cue.
            # A binding fixes the sibling contract before its source is selected.
            alternate = int(i != 0)
            child_scope = scope ^ (alternate if level < 4 else 0)
            child_edit = edit ^ (alternate if level in (1, 2, 4) else 0)
            child_id = build(level, child_scope, child_edit)
            links.append({"key": f"{_KEY_NAMES[level]}-{next(numbers):08x}", "component": child_id})
        record["selector_name"] = _SELECTORS[level]
        record["selector"] = links[0]["key"]
        rng.shuffle(links)
        record["links"] = links

    def build(level: int, scope: int, edit: int) -> str:
        component = f"record-{next(numbers):08x}"
        kind = LEVELS[level]
        record = records[component] = {"kind": kind, "component": component}
        case = cases[(scope, edit)]
        if kind == "source":
            leaves[component] = case
            record.update(
                selector_name=None,
                selector=None,
                links=[],
                operation=case.broken.operation,
                threshold=case.broken.argument,
                source=_render("retention", case.broken),
                summary="This source snapshot contains the retention function.",
            )
        else:
            attach(record, level + 1, scope, edit)
            if kind == "binding":
                sibling = next(leaf for leaf in case.layout.siblings if leaf.override is None)
                record.update(
                    candidates={"shared": case.layout.owner, "local": case.layout.target.component},
                    sibling=sibling.component,
                    sibling_expected=sibling.declared,
                    summary=f"{sibling.component} inherits the shared policy. Its contract caps "
                    f"retention at {sibling.declared} days.",
                )
            else:
                record["summary"] = {
                    "manifest": "The run manifest records which exporter revision handled the run.",
                    "revision": "The exporter revision names its effective configuration.",
                    "configuration": "The configuration names the binding used by this export.",
                }[kind]
        return component

    report = cases[(0, 0)].report()
    del report["depth"], report["leaves"]
    report.update(version=REVISION_VERSION, kind="export")
    attach(report, 0, rng.randrange(2), rng.randrange(2))
    report.update(investigation_levels=len(LEVELS), source_snapshots=len(leaves))
    manifest = next(x["component"] for x in report["links"] if x["key"] == report["selector"])
    first = records[manifest]["selector"]
    second = next(x["key"] for x in records[manifest]["links"] if x["key"] != first)
    return _Layout(report, records, manifest, {"a": first, "b": second}, leaves)


def compact_case(seed: int) -> JsonObject:
    """Export one pair for an offline viewer. Member grades and routes are grader-only."""
    layout = _layout(seed)
    members = {}
    for member in MEMBERS:
        route = layout.route(member)
        case = layout.leaves[route[-1]]
        candidates = layout.records[route[-2]]["candidates"]
        grades = {}
        for scope, component in candidates.items():
            grades[scope] = {}
            for edit in _EDITS:
                grade = case.grade(component, edit, [])
                for field in ("passed", "summary", "evidence", "evidence_complete"):
                    del grade[field]
                grades[scope][edit] = grade
        members[member] = {
            "report": layout.report,
            "manifest_selector": layout.selectors[member],
            "route": route,
            "scope": "local" if case.local_override else "shared",
            "edit": "bound" if case.broken.operation == "max" else "threshold",
            "grade_table": grades,
        }
    return deepcopy(
        {
            "layout_signature": list(layout_signature(seed)),
            "manifest": layout.manifest,
            "records": layout.records,
            "members": members,
        }
    )


class RevisionEnv:
    """Read any discovered record, then submit one cited repair within the action budget."""

    def __init__(self, *, budget: int = BUDGET):
        if type(budget) is not int or budget < 1:
            raise ValueError("Budget must be a positive integer.")
        self.budget = budget
        self._layout: _Layout | None = None
        self._member = MEMBERS[0]
        self._visible: set[str] = set()
        self._inspected: set[str] = set()
        self._first: dict[str, str] = {}
        self._steps = 0
        self._ended = self._success = False

    def _observation(self, event: str, data: JsonObject) -> JsonObject:
        return {"event": event, "data": deepcopy(data), "remaining": self.budget - self._steps}

    def _info(self) -> JsonObject:
        return {"steps": self._steps, "budget": self.budget, "success": self._success}

    def reset(self, seed: int, member: str = MEMBERS[0]) -> tuple[JsonObject, JsonObject]:
        if member not in MEMBERS:
            raise ValueError("Choose member a or b.")
        if type(seed) is not int:
            raise ValueError("Seed must be a signed 64-bit integer.")
        self._layout = _layout(seed)
        self._member = member
        self._visible = {x["component"] for x in self._layout.report["links"]}
        self._inspected.clear()
        self._first.clear()
        self._steps = 0
        self._ended = self._success = False
        return self._observation("report", self._layout.report), self._info()

    def _grade(self, component: str, edit: str, evidence: list[str]) -> JsonObject:
        layout = self._layout
        assert layout is not None
        route = layout.route(self._member)
        case = layout.leaves[route[-1]]
        grade = case.grade(component, edit, [])
        level_evidence = [key in evidence for key in route]
        evidence_complete = [key for key in evidence if key in route] == route
        choices = [self._first.get(kind) for kind in LEVELS]
        first_correct = [choice == key for choice, key in zip(choices, route, strict=True)]
        grade.update(
            active_route=route,
            active_revision=layout.selectors[self._member],
            first_choices=choices,
            first_choice_correct=first_correct,
            first_wrong_level=next(
                (kind for kind, correct in zip(LEVELS, first_correct, strict=True) if not correct),
                None,
            ),
            level_evidence=level_evidence,
            evidence=list(evidence),
            evidence_complete=evidence_complete,
            passed=grade["failures"] == 0 and evidence_complete,
            summary=f"The {edit} edit on the {grade['scope']} policy failed {grade['failures']} "
            f"behavioral checks. The submission cites {sum(level_evidence)} of five active records "
            + ("in order." if evidence_complete else "without a complete ordered route."),
        )
        return grade

    def _submit(self, action, **parameters):
        _fields(action, {"type", "component", "edit", "evidence", *parameters})
        evidence = action["evidence"]
        if not isinstance(evidence, list) or not all(
            isinstance(key, str) and key in self._inspected for key in evidence
        ):
            raise ValueError("Cite only records inspected in this episode.")
        return self._grade(
            _string(action["component"], "component"),
            _string(action["edit"], "edit"),
            evidence,
            **parameters,
        )

    def step(self, action: JsonObject) -> Step:
        if self._layout is None or self._ended:
            raise RuntimeError("Call reset before taking another step.")
        self._steps += 1
        action_type = action.get("type") if isinstance(action, dict) else None
        terminated = action_type == "submit"
        try:
            if action_type == "inspect":
                _fields(action, {"type", "component"})
                component = _string(action["component"], "component")
                if component not in self._visible:
                    raise ValueError("Inspect a record referenced by an observation.")
                data = self._layout.read(component, self._member)
                self._inspected.add(component)
                self._first.setdefault(data["kind"], component)
                self._visible.update(link["component"] for link in data["links"])
                event, reward = "inspection", -0.01
            elif terminated:
                data = self._submit(action)
                self._success = data["passed"]
                event, reward = "submission", 1.0 if self._success else -1.0
            else:
                raise ValueError("Choose inspect or submit.")
        except ValueError as exc:
            event, data = "error", {"message": str(exc)}
            reward = -1.0 if terminated else -0.05
        truncated = not terminated and self._steps >= self.budget
        self._ended = terminated or truncated
        return self._observation(event, data), reward, terminated, truncated, self._info()
