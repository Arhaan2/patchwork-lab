"""Matched retention failures in which the same edit has two possible owners."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

from .environment import JsonObject, Step, _fields, _string
from .scenarios import _evaluate, _Hierarchy, _parse, _Policy, reference_source

SCOPE_VERSION = "patchwork-scope-1"


@dataclass(frozen=True)
class _Leaf:
    component: str
    declared: int
    override: int | None


@dataclass(frozen=True)
class _ScopeCase:
    owner: str
    current: int
    request: int
    target: _Leaf
    siblings: tuple[_Leaf, ...]
    records: tuple[tuple[str, str], ...]
    depth: int

    def report(self) -> JsonObject:
        return {
            "version": SCOPE_VERSION,
            "family": "retention",
            "depth": self.depth,
            "leaves": 1000,
            "component": self.target.component,
            "fixture": {"requested_days": self.request},
            "expected": self.target.declared,
            "actual": self.current,
            "candidates": {"shared": self.owner, "local": self.target.component},
            "records": [{"component": component, "kind": kind} for component, kind in self.records],
            "summary": f"{self.target.component} retained data for {self.current} days. "
            f"Its contract caps retention at {self.target.declared} days.",
        }

    def inspect(self, component: str) -> JsonObject:
        kind = dict(self.records).get(component)
        if kind is None:
            raise ValueError("Choose one of the published evidence records.")
        source = None
        if kind == "source":
            expected, actual = None, self.current
            source = reference_source("retention", self.current)
            summary = f"The shared module {self.owner} currently caps retention at {actual} days."
        else:
            leaf = next(sibling for sibling in self.siblings if sibling.component == component)
            expected = leaf.declared
            actual = self.current if leaf.override is None else leaf.override
            if kind == "inherited":
                summary = f"{component} inherits the shared rule from {self.owner}."
            else:
                summary = f"{component} has its own local override."
                source = reference_source("retention", actual)
            summary += (
                f" Its contract caps retention at {expected} days. Its current cap is {actual}."
            )
        return {
            "component": component,
            "kind": kind,
            "expected": expected,
            "actual": actual,
            "source": source,
            "summary": summary,
        }

    def grade(self, component: str, source: str) -> JsonObject:
        if component not in (self.owner, self.target.component):
            raise ValueError("Choose the shared module or the reported component for the edit.")
        replacement = _parse("retention", source)
        shared_edit = component == self.owner
        outcomes = []
        for leaf in (self.target, *self.siblings):
            before = self.current if leaf.override is None else leaf.override
            changed = leaf.component == component or (shared_edit and leaf.override is None)
            after = replacement if changed else _Policy("min", before)
            # Probe both sides of each boundary. This also rejects a constant that
            # happens to repair the public example, regardless of selected scope.
            probes = {0, leaf.declared - 1, leaf.declared, leaf.declared + 1, self.request, 366}
            was_healthy = all(min(days, before) == min(days, leaf.declared) for days in probes)
            failed = sum(
                _evaluate("retention", after, {"requested_days": days}) != min(days, leaf.declared)
                for days in probes
            )
            outcomes.append(
                {
                    "component": leaf.component,
                    "expected": min(self.request, leaf.declared),
                    "before": min(self.request, before),
                    "after": _evaluate("retention", after, {"requested_days": self.request}),
                    "was_healthy": was_healthy,
                    "passed": failed == 0,
                    "checks": len(probes),
                    "failures": failed,
                }
            )
        target, *siblings = outcomes
        regressions = sum(row["was_healthy"] and not row["passed"] for row in siblings)
        siblings_passed = sum(row["passed"] for row in siblings)
        failures = sum(row["failures"] for row in outcomes)
        return {
            "scope": "shared" if shared_edit else "local",
            "component": component,
            "source_before": reference_source("retention", self.current) if shared_edit else None,
            "source_after": source,
            "passed": failures == 0,
            "target_passed": target["passed"],
            "sibling_regressions": regressions,
            "healthy_siblings": sum(row["was_healthy"] for row in siblings),
            "siblings": len(siblings),
            "siblings_passed": siblings_passed,
            "checks": sum(row["checks"] for row in outcomes),
            "failures": failures,
            "outcomes": outcomes,
            "summary": f"The target {'passed' if target['passed'] else 'failed'}. "
            f"{siblings_passed} of {len(siblings)} siblings passed. "
            f"Previously healthy siblings regressed: {regressions}.",
        }


def _make_case(seed: int, member: str) -> _ScopeCase:
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("Seed must be a signed 64-bit integer.")
    if member not in ("shared", "local"):
        raise ValueError("Pair member must be shared or local.")
    digest = hashlib.sha256(f"{SCOPE_VERSION}/{seed}".encode()).digest()
    rng = random.Random(int.from_bytes(digest, "big"))
    depth = rng.choice((7, 8))
    widths = [1000]
    for _ in range(depth - 2):
        fanout = rng.randint(2, 4)
        widths.append((widths[-1] + fanout - 1) // fanout)
    widths.append(1)
    names = ("workspace", "division", "portfolio", "service", "package", "group", "unit")
    stride = rng.randrange(1, 8192, 2)
    tree = _Hierarchy(
        (*names[: depth - 1], "component"),
        tuple(reversed(widths)),
        rng.randrange(8192),
        stride,
        pow(stride, -1, 8192),
    )
    # Choose a nearby owner with room for an inheriting and a protected
    # sibling. Walk up another level in some layouts to vary the ownership.
    level = depth - 1
    owner = (level, rng.randrange(1000))
    branch = [owner]
    for ancestor in list(tree.lineage(owner))[1:]:
        branch = [ancestor]
        while branch[0][0] < level:
            branch = [child for node in branch for child in tree.children(node)]
        owner = ancestor
        if len(branch) >= 5 or (len(branch) >= 3 and rng.randrange(2) == 0):
            break
    owner_id = tree.key(owner)
    leaves = [tree.key(node) for node in branch]
    rng.shuffle(leaves)
    target_id, *sibling_ids = leaves
    desired = rng.randint(10, 60)
    current = desired + rng.randint(5, 50)
    request = current + rng.randint(1, 20)
    n_inherited = rng.randrange(1, len(sibling_ids))
    inherited = tuple(
        _Leaf(key, desired if member == "shared" else current, None)
        for key in sibling_ids[:n_inherited]
    )
    protected = []
    for key in sibling_ids[n_inherited:]:
        cap = rng.choice((desired, current, rng.randint(5, 100)))
        protected.append(_Leaf(key, cap, cap))
    records = [
        (rng.choice(inherited).component, "inherited"),
        (rng.choice(protected).component, "protected"),
        (owner_id, "source"),
    ]
    rng.shuffle(records)
    return _ScopeCase(
        owner_id,
        current,
        request,
        _Leaf(target_id, desired, None),
        (*inherited, *protected),
        tuple(records),
        depth,
    )


class ScopeEnv:
    """A single-attempt scope decision. Both members share all initial observations.

    Every inspection costs one step. The first submission ends the episode,
    including malformed submissions. Budget exhaustion without a submission
    truncates it. A guessed edit can pass behavioral grading on an individual
    episode, so evaluate both members together to measure use of evidence.
    """

    def __init__(self, *, budget: int = 4):
        if type(budget) is not int or budget < 1:
            raise ValueError("budget must be a positive integer.")
        self.budget = budget
        self._case: _ScopeCase | None = None
        self._inspected: set[str] = set()
        self._steps = 0
        self._finished = False
        self._success = False

    def _info(self) -> JsonObject:
        return {"steps": self._steps, "budget": self.budget, "success": self._success}

    def _observation(self, event: str, data: JsonObject) -> JsonObject:
        return {"event": event, "data": data, "remaining": self.budget - self._steps}

    def reset(self, seed: int, member: str = "shared") -> tuple[JsonObject, JsonObject]:
        self._case = _make_case(seed, member)
        self._steps = 0
        self._finished = self._success = False
        self._inspected.clear()
        return self._observation("report", self._case.report()), self._info()

    def step(self, action: JsonObject) -> Step:
        if self._case is None or self._finished or self._steps >= self.budget:
            raise RuntimeError("Call reset before taking another step.")
        self._steps += 1
        kind = action.get("type") if isinstance(action, dict) else None
        self._finished = kind == "submit"
        try:
            if kind == "inspect":
                _fields(action, {"type", "component"})
                component = _string(action["component"], "component")
                data = self._case.inspect(component)
                self._inspected.add(component)
                event, reward = "inspection", -0.01
            elif kind == "submit":
                _fields(action, {"type", "component", "source", "evidence"})
                evidence = action["evidence"]
                if not isinstance(evidence, list) or not all(
                    isinstance(item, str) and item in self._inspected for item in evidence
                ):
                    raise ValueError("Cite only inspected evidence records.")
                component = _string(action["component"], "component")
                source = _string(action["source"], "source")
                data = self._case.grade(component, source)
                data["evidence"] = list(evidence)
                self._success = data["passed"]
                event, reward = "submission", 1.0 if self._success else -1.0
            else:
                raise ValueError("Choose inspect or submit.")
        except ValueError as exc:
            event, data = "error", {"message": str(exc)}
            reward = -1.0 if self._finished else -0.05
        truncated = self._steps == self.budget and not self._finished
        return self._observation(event, data), reward, self._finished, truncated, self._info()
