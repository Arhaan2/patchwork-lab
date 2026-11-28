"""Budgeted, deterministic, in-process episodes for defensive policy repair."""

from __future__ import annotations

from copy import deepcopy
from itertools import pairwise
from typing import Any

from .scenarios import Scenario, generate

JsonObject = dict[str, Any]
Step = tuple[JsonObject, float, bool, bool, JsonObject]


def _fields(value: object, required: set[str], optional: tuple[str, ...] = ()) -> JsonObject:
    if not isinstance(value, dict):
        raise ValueError("Expected an action object.")
    if not required.issubset(value) or value.keys() - required - set(optional):
        raise ValueError(
            f"Expected fields {', '.join(sorted(required))}."
            + (f" Optional fields are {', '.join(optional)}." if optional else "")
        )
    return value


def _string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a nonempty string.")
    return value


class RepairEnv:
    """A JSON action/observation interface with Gym-style episode boundaries.

    An inspection costs one step and records the component as observed. Checks
    can preview one proposed source replacement. A submission must cite the
    inspected leaf-to-module lineage and pass the scenario's independent grader.
    Only a passing submission ends an episode early. All valid and invalid
    actions count toward the budget. Calling reset discards the entire episode.
    """

    def __init__(self, *, depth: int = 8, leaves: int = 1000, budget: int = 24):
        if type(budget) is not int or budget < 1:
            raise ValueError("budget must be a positive integer.")
        self.depth = depth
        self.leaves = leaves
        self.budget = budget
        self._scenario: Scenario | None = None
        self._parents: dict[str, str | None] = {}
        self._reported = ""
        self._steps = 0
        self._success = False

    def _observation(self, event: str, data: JsonObject) -> JsonObject:
        return {"event": event, "data": deepcopy(data), "remaining": self.budget - self._steps}

    def _info(self) -> JsonObject:
        return {"steps": self._steps, "budget": self.budget, "success": self._success}

    def reset(self, seed: int) -> tuple[JsonObject, JsonObject]:
        scenario = generate(seed, depth=self.depth, leaves=self.leaves)
        report = scenario.report()
        self._scenario = scenario
        self._reported = report["component"]
        self._parents.clear()
        self._steps = 0
        self._success = False
        return self._observation("report", report), self._info()

    def _has_evidence(self, evidence: object, component: str) -> bool:
        if not isinstance(evidence, list) or not (1 <= len(evidence) <= len(self._parents)):
            return False
        if evidence[0] != self._reported or evidence[-1] != component:
            return False
        if any(not isinstance(node, str) or node not in self._parents for node in evidence):
            return False
        return all(self._parents[node] == parent for node, parent in pairwise(evidence))

    def _apply(self, scenario: Scenario, action: object) -> tuple[str, JsonObject]:
        if not isinstance(action, dict):
            raise ValueError("Expected an action object.")
        kind = action.get("type")
        component = _string(action.get("component"), "component")
        if kind == "inspect":
            _fields(action, {"type", "component"})
            record = scenario.inspect(component)
            self._parents[component] = record["parent"]
            return "inspection", record
        if kind == "check":
            _fields(action, {"type", "component"}, ("patch",))
            replacement = None
            if "patch" in action:
                patch = _fields(action["patch"], {"component", "source"})
                replacement = (
                    _string(patch["component"], "component"),
                    _string(patch["source"], "source"),
                )
            return "check", scenario.check(component, replacement=replacement)
        if kind == "submit":
            _fields(action, {"type", "component", "source", "evidence"})
            source = _string(action["source"], "source")
            if not self._has_evidence(action["evidence"], component):
                return "submission", {
                    "passed": False,
                    "reason": "Cite the complete inspected lineage from the reported "
                    "component through the edited module, in that order.",
                }
            grade = scenario.grade(component, source)
            self._success = grade["passed"]
            return "submission", {
                **grade,
                "reason": (
                    "All contract and preservation checks passed."
                    if self._success
                    else "The patch failed one or more contract or preservation checks."
                ),
            }
        raise ValueError("Unknown action type. Choose inspect, check, or submit.")

    def step(self, action: JsonObject) -> Step:
        if self._scenario is None or self._success or self._steps >= self.budget:
            raise RuntimeError("Call reset before taking another step.")
        self._steps += 1
        try:
            event, data = self._apply(self._scenario, action)
        except ValueError as exc:
            event, data = "error", {"message": str(exc)}
        reward = -0.01
        if self._success:
            reward = 1.0
        elif event in ("error", "submission"):
            reward = -0.05
        truncated = self._steps == self.budget and not self._success
        return self._observation(event, data), reward, self._success, truncated, self._info()
