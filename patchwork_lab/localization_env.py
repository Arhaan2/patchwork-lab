"""Locate one synthetic export by testing its retention batch, then repair the export."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from functools import lru_cache

from .consumer_env import BUDGET, MEMBERS, _effective_cap
from .environment import JsonObject, Step, _fields, _string
from .scale_env import ScaleEnv, _layout, split_for_seed
from .scenarios import _Policy

LOCALIZATION_VERSION = "patchwork-localization-1"
EXPORTS = 1000
GROUP_BUDGET = 10


@dataclass(frozen=True, slots=True)
class _Export:
    component: str
    contract_cap: int
    installed_cap: int

    def outputs(self, request: int) -> tuple[int, int]:
        return min(request, self.contract_cap), min(request, self.installed_cap)

    def fails(self, request: int) -> bool:
        expected, actual = self.outputs(request)
        return expected != actual


@dataclass(frozen=True)
class _Batch:
    exports: tuple[_Export, ...]
    request: int
    expected: int
    actual: int


@lru_cache(maxsize=8)
def _batch(seed: int) -> _Batch:
    layout = _layout(seed)
    report = layout.report
    request = report["fixture"]["requested_days"]
    source = layout.records[layout.route[6]]
    policy = _Policy(source["operation"], source["threshold"])
    target = _Export(
        report["component"], report["expected"], _effective_cap(policy, source["fallback_cap"])
    )
    rng = random.Random(hashlib.sha256(f"{LOCALIZATION_VERSION}/{seed}".encode()).digest())
    exports = [target]
    ids = {target.component}
    while len(exports) < EXPORTS:
        component = f"export-{rng.getrandbits(32):08x}"
        if component not in ids:
            cap = rng.randint(1, 180)
            exports.append(_Export(component, cap, cap))
            ids.add(component)
    rng.shuffle(exports)
    # The batch covers exports only. Other consumers of the target's rule have
    # their own contracts, which the subsequent native repair grader exercises.
    failures = [export.outputs(request) for export in exports if export.fails(request)]
    if failures != [(report["expected"], report["actual"])]:
        raise ValueError("Batch outputs disagree with the active retention rule.")
    expected, actual = failures[0]
    return _Batch(tuple(exports), request, expected, actual)


class LocalizationEnv:
    """Ten batch checks, one irrevocable export selection, then ten native repair actions."""

    _repair_type = ScaleEnv
    _load_batch = staticmethod(_batch)
    _request_field = "requested_days"

    def __init__(self, *, budget: int = BUDGET, group_budget: int = GROUP_BUDGET):
        if type(group_budget) is not int or group_budget < 1:
            raise ValueError("Group budget must be a positive integer.")
        self._repair = self._repair_type(budget=budget)
        self.budget = budget
        self.group_budget = group_budget
        self._batch: _Batch | None = None
        self._ended = True

    def _batch_for_member(self, seed, member):
        return self._load_batch(seed)

    def reset(self, seed: int, member: str = MEMBERS[0]) -> tuple[JsonObject, JsonObject]:
        if member not in MEMBERS:
            raise ValueError("Choose member a or b.")
        split_for_seed(seed)
        self._batch = self._batch_for_member(seed, member)
        self._seed, self._member = seed, member
        self._checks = 0
        self._opened = self._ended = False
        data = {
            "exports": [export.component for export in self._batch.exports],
            self._request_field: self._batch.request,
            "expected": self._batch.expected,
            "actual": self._batch.actual,
            "failures": 1,
        }
        return self._observation("batch", data), self._info()

    def _observation(self, event: str, data: JsonObject) -> JsonObject:
        return {"event": event, "data": data, "remaining": self.group_budget - self._checks}

    def _info(self, repair_info: JsonObject | None = None) -> JsonObject:
        return {
            "phase": "repair" if repair_info is not None else "localize",
            "group_checks": self._checks,
            "group_budget": self.group_budget,
            "repair_budget": self.budget,
            **(
                repair_info
                if repair_info is not None
                else {"steps": self._checks, "budget": self.group_budget, "success": False}
            ),
        }

    def _select(self, action: JsonObject) -> Step:
        _fields(action, {"type", "component"})
        component = _string(action["component"], "component")
        batch = self._batch
        assert batch is not None
        selected = next((e for e in batch.exports if e.component == component), None)
        if selected is None:
            raise ValueError("Choose an export ID from the batch manifest.")
        if not selected.fails(batch.request):
            expected, actual = selected.outputs(batch.request)
            self._ended = True
            data = {"component": component, "expected": expected, "actual": actual}
            return self._observation("miss", data), -1.0, True, False, self._info()
        observation, info = self._repair.reset(self._seed, self._member)
        if observation["data"]["component"] != component:
            raise RuntimeError("The failing batch export differs from the repair target.")
        self._opened = True
        return observation, 1.0, False, False, self._info(info)

    def _check_group(self, action: JsonObject) -> JsonObject:
        _fields(action, {"type", "start", "stop"})
        if action["type"] != "check_group":
            raise ValueError("Choose check_group or select_export.")
        start, stop = action["start"], action["stop"]
        if (
            type(start) is not int
            or type(stop) is not int
            or not 0 <= start < stop <= len(self._batch.exports)
        ):
            raise ValueError("Use a nonempty, zero-based half-open interval in the manifest.")
        failures = sum(e.fails(self._batch.request) for e in self._batch.exports[start:stop])
        return {"start": start, "stop": stop, "checked": stop - start, "failed": failures > 0}

    def step(self, action: JsonObject) -> Step:
        if self._batch is None or self._ended:
            raise RuntimeError("Call reset before taking another step.")
        if self._opened:
            observation, reward, terminated, truncated, info = self._repair.step(action)
            self._ended = terminated or truncated
            return observation, reward, terminated, truncated, self._info(info)
        selecting = isinstance(action, dict) and action.get("type") == "select_export"
        if not selecting and self._checks == self.group_budget:
            self._ended = True
            data = {"message": "Check budget exhausted. An export selection was required."}
            return self._observation("error", data), -1.0, False, True, self._info()
        if not selecting:
            self._checks += 1
        try:
            if selecting:
                return self._select(action)
            data = self._check_group(action)
            return self._observation("group_check", data), -0.01, False, False, self._info()
        except ValueError as exc:
            self._ended = selecting
            return (
                self._observation("error", {"message": str(exc)}),
                -1.0 if selecting else -0.05,
                selecting,
                False,
                self._info(),
            )
