"""Trace one retention failure and repair the owning module with a single source edit."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

from .environment import JsonObject, Step, _fields, _string
from .scenarios import _evaluate, _Policy, _render
from .scope_env import _make_case, _ScopeCase

TRACE_VERSION = "patchwork-trace-1"
BUDGET = 5
MEMBERS = ("shared-threshold", "shared-bound", "local-threshold", "local-bound")


@dataclass
class _TraceCase:
    layout: _ScopeCase
    local_override: bool
    broken: _Policy
    ids: dict[str, str]
    children: dict[str, list[str]]

    def links(self, kind: str) -> list[dict[str, str]]:
        return [{"role": role, "component": self.ids[role]} for role in self.children.get(kind, ())]

    def report(self) -> JsonObject:
        layout = self.layout
        # Both defective expressions return the request itself at this input.
        fixture = {"requested_days": layout.current}
        actual = _evaluate("retention", self.broken, fixture)
        return {
            "version": TRACE_VERSION,
            "kind": "export",
            "component": layout.target.component,
            "depth": layout.depth,
            "leaves": 1000,
            "fixture": fixture,
            "actual": actual,
            "expected": layout.target.declared,
            "links": self.links("export"),
            "summary": f"The export retained a record for {actual} days. Its contract caps "
            f"retention at {layout.target.declared} days.",
        }

    def inspect(self, kind: str) -> JsonObject:
        layout = self.layout
        record = {"component": self.ids[kind], "kind": kind, "links": self.links(kind)}
        if kind == "configuration":
            record["summary"] = "The active export configuration references its policy binding."
        elif kind == "binding":
            record["candidates"] = {"shared": layout.owner, "local": layout.target.component}
            record["summary"] = (
                "The binding identifies the shared module and the export override slot. "
                "Read the sibling contract and the effective source to choose a repair."
            )
        elif kind == "sibling":
            sibling = next(leaf for leaf in layout.siblings if leaf.override is None)
            record.update(
                sibling=sibling.component,
                owner=layout.owner,
                expected=sibling.declared,
                summary=f"{sibling.component} inherits the shared rule. Its contract caps "
                f"retention at {sibling.declared} days.",
            )
        elif kind == "source":
            record.update(
                source=_render("retention", self.broken),
                operation=self.broken.operation,
                threshold=self.broken.argument,
                summary="The export resolves to this retention function.",
            )
        else:
            record["summary"] = {
                "archive": "This archive entry records the completed export.",
                "audit": "This entry records when the configuration was reviewed.",
                "catalog": "This catalog entry lists the owner of the export documentation.",
            }[kind]
        return record

    def complete_evidence(self, evidence: list[str]) -> bool:
        # Public links can only be followed once their originating record was
        # opened. The citation reproduces that path, with either final read first.
        required = [self.ids[k] for k in ("configuration", "binding", "sibling", "source")]
        if not set(required).issubset(evidence):
            return False
        config, binding, sibling, source = map(evidence.index, required)
        return config < binding < min(sibling, source)

    def grade(self, component: str, edit: str, evidence: list[str]) -> JsonObject:
        layout = self.layout
        if component not in (layout.owner, layout.target.component):
            raise ValueError("Choose one of the shared or local destinations in the binding.")
        if edit not in ("threshold", "bound"):
            raise ValueError("Choose the threshold or bound edit.")
        desired = layout.target.declared
        # Both edits operate on the effective source read by the export.
        # Each preserves the field it does not edit, including any defect there.
        replacement = (
            _Policy(self.broken.operation, desired)
            if edit == "threshold"
            else _Policy("min", self.broken.argument)
        )
        canonical = _Policy("min", desired)
        shared_edit = component == layout.owner
        shared_before = _Policy("min", layout.current) if self.local_override else self.broken
        outcomes = []
        owner_works = True
        for leaf in (layout.target, *layout.siblings):
            target = leaf.component == layout.target.component
            inherits = leaf.override is None and not (target and self.local_override)
            if inherits:
                before = shared_before
            elif target:
                before = self.broken
            else:
                before = _Policy("min", leaf.override)
            changed = (target and not shared_edit) or (shared_edit and inherits)
            after = replacement if changed else before
            # Test boundaries and both sides. The opening fixture alone also
            # accepts an edit that caps just the export in a shared failure.
            inputs = sorted(
                {
                    0,
                    leaf.declared - 1,
                    leaf.declared,
                    leaf.declared + 1,
                    desired,
                    layout.current,
                    366,
                }
            )
            failures = 0
            healthy = True
            for days in inputs:
                sample = {"requested_days": days}
                expected = min(days, leaf.declared)
                healthy &= _evaluate("retention", before, sample) == expected
                failures += _evaluate("retention", after, sample) != expected
                owner_works &= (
                    _evaluate("retention", canonical if changed else before, sample) == expected
                )
            example = {"requested_days": layout.current}
            outcomes.append(
                {
                    "component": leaf.component,
                    "expected": min(layout.current, leaf.declared),
                    "before": _evaluate("retention", before, example),
                    "after": _evaluate("retention", after, example),
                    "was_healthy": healthy,
                    "passed": failures == 0,
                    "checks": len(inputs),
                    "failures": failures,
                }
            )
        focal, *siblings = outcomes
        regressions = sum(row["was_healthy"] and not row["passed"] for row in siblings)
        failures = sum(row["failures"] for row in outcomes)
        evidence_complete = self.complete_evidence(evidence)
        scope = "shared" if shared_edit else "local"
        if shared_edit:
            previous = _render("retention", shared_before)
        elif self.local_override:
            previous = _render("retention", self.broken)
        else:
            previous = None
        return {
            "component": component,
            "scope": scope,
            "edit": edit,
            "source_before": _render("retention", self.broken),
            "destination_before": previous,
            "source_after": _render("retention", replacement),
            "scope_correct": owner_works,
            "edit_correct": replacement == canonical,
            "target_passed": focal["passed"],
            "evidence_complete": evidence_complete,
            "evidence": list(evidence),
            "healthy_siblings": sum(r["was_healthy"] for r in siblings),
            "sibling_regressions": regressions,
            "siblings": len(siblings),
            "siblings_passed": sum(row["passed"] for row in siblings),
            "outcomes": outcomes,
            "checks": sum(row["checks"] for row in outcomes),
            "failures": failures,
            "passed": failures == 0 and evidence_complete,
            "summary": f"The {edit} edit was submitted to the {scope} policy. "
            f"{failures} behavioral checks failed and {regressions} healthy siblings regressed. "
            + ("The trace is complete." if evidence_complete else "The trace is incomplete."),
        }


def _generate(seed: int, member: str) -> _TraceCase:
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("Seed must be a signed 64-bit integer.")
    if member not in MEMBERS:
        raise ValueError(f"Choose one of {', '.join(MEMBERS)}.")
    scope, defect = member.split("-")
    digest = hashlib.sha256(f"{TRACE_VERSION}/{seed}".encode()).digest()
    layout = _make_case(int.from_bytes(digest[:8], "big", signed=True), scope)
    rng = random.Random(int.from_bytes(digest[8:], "big"))
    children = {
        "export": ["configuration", "archive"],
        "configuration": ["binding", "audit"],
        "binding": ["sibling", "source", "catalog"],
    }
    roles = [role for group in children.values() for role in group]
    numbers = rng.sample(range(2**24), len(roles))
    ids = {role: f"record-{n:06x}" for role, n in zip(roles, numbers, strict=True)}
    for group in children.values():
        rng.shuffle(group)
    broken = (
        _Policy("min", layout.current)
        if defect == "threshold"
        else _Policy("max", layout.target.declared)
    )
    return _TraceCase(layout, scope == "local", broken, ids, children)


class TraceEnv:
    """JSON action interface for matched four-way retention repair investigations."""

    def __init__(self, *, budget: int = BUDGET):
        if type(budget) is not int or budget < 1:
            raise ValueError("Budget must be a positive integer.")
        self.budget = budget
        self._case: _TraceCase | None = None
        self._visible: dict[str, str] = {}
        self._inspected: set[str] = set()
        self._steps = 0
        self._ended = self._success = False

    def _observation(self, event: str, data: dict) -> JsonObject:
        return {"event": event, "data": data, "remaining": self.budget - self._steps}

    def _info(self) -> JsonObject:
        return {"steps": self._steps, "budget": self.budget, "success": self._success}

    def reset(self, seed: int, member: str = MEMBERS[0]) -> tuple[JsonObject, JsonObject]:
        self._case = _generate(seed, member)
        report = self._case.report()
        self._visible = {link["component"]: link["role"] for link in report["links"]}
        self._inspected.clear()
        self._steps = 0
        self._ended = self._success = False
        return self._observation("report", report), self._info()

    def step(self, action: JsonObject) -> Step:
        if self._case is None or self._ended:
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
                data = self._case.inspect(self._visible[component])
                self._inspected.add(component)
                self._visible.update((link["component"], link["role"]) for link in data["links"])
                event, reward = "inspection", -0.01
            elif terminated:
                _fields(action, {"type", "component", "edit", "evidence"})
                evidence = action["evidence"]
                if not isinstance(evidence, list) or not all(
                    isinstance(key, str) and key in self._inspected for key in evidence
                ):
                    raise ValueError("Cite only evidence inspected in the current episode.")
                data = self._case.grade(
                    _string(action["component"], "component"),
                    _string(action["edit"], "edit"),
                    evidence,
                )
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
