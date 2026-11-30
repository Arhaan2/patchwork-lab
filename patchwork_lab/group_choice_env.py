"""Choose a group to check in a synthetic retention batch with a fallible operational clue."""

from __future__ import annotations

import hashlib
import random
from functools import lru_cache

from .consumer_env import MEMBERS
from .environment import JsonObject, _fields, _string
from .localization_env import LocalizationEnv, _batch

GROUP_CHOICE_VERSION = "patchwork-group-choice-1"
_GROUP_LABELS = {
    "half": "First half of remaining exports",
    "revision": "Exports on the recent revision",
    "schedule": "Exports on the changed schedule",
}
_SIGNALS = {
    "revision": "The batch report cites a recent export revision.",
    "schedule": "The batch report cites a change in the export schedule.",
    "none": "The batch report cites no recent change.",
}


@lru_cache(maxsize=8)
def _batch_context(seed: int) -> tuple[str, dict[str, frozenset[str]]]:
    return _cohorts_for_batch(seed, _batch(seed))


def _cohorts_for_batch(seed, batch) -> tuple[str, dict[str, frozenset[str]]]:
    exports = [e.component for e in batch.exports]
    rng = random.Random(hashlib.sha256(f"{GROUP_CHOICE_VERSION}/{seed}".encode()).digest())
    signal = rng.choice(tuple(_SIGNALS))
    # Incident reports name a real cohort but can cite an unrelated change. Conditional
    # sampling makes the clue informative without altering the existing failed export or
    # its repair. Group membership is published in manifest order, including for that export.
    target = next(e.component for e in batch.exports if e.fails(batch.request))
    others = [component for component in exports if component != target]
    cohorts = {}
    for group, sizes in (("revision", (64, 96, 128)), ("schedule", (96, 144, 192))):
        size = rng.choice(sizes)
        if group == signal:
            relevant = rng.randrange(5) != 0
            members = rng.sample(others, size - relevant)
            if relevant:
                members.append(target)
        else:
            members = rng.sample(exports, size)
        cohorts[group] = frozenset(members)
    return signal, cohorts


def offered_groups(ids, cohorts):
    """Named, distinct checks available for the current public candidate list."""
    if len(ids) < 2:
        return {}
    offered = {"half": frozenset(ids[: len(ids) // 2])}
    for group, members in cohorts.items():
        subset = frozenset(members).intersection(ids)
        if 0 < len(subset) < len(ids) and subset not in offered.values():
            offered[group] = subset
    return offered


def group_options(groups):
    return [
        {"group": group, "label": _GROUP_LABELS[group], "count": len(members)}
        for group, members in groups.items()
    ]


class GroupChoiceEnv(LocalizationEnv):
    """Group tests consume the original localization budget. Repair uses the native handoff."""

    _load_context = staticmethod(_batch_context)

    def reset(self, seed: int, member: str = MEMBERS[0]) -> tuple[JsonObject, JsonObject]:
        opening, info = super().reset(seed, member)
        self._signal, self._cohorts = self._load_context(seed)
        self._survivors = self._batch.exports
        manifest = opening["data"]["exports"]
        opening["data"].update(
            **self._choices(),
            cohorts={
                group: [export for export in manifest if export in members]
                for group, members in self._cohorts.items()
            },
        )
        return opening, info

    def _choices(self) -> JsonObject:
        ids = [e.component for e in self._survivors]
        self._offered = (
            offered_groups(ids, self._cohorts) if self._checks < self.group_budget else {}
        )
        return {
            "candidates": ids,
            "clue": {"signal": self._signal, "label": _SIGNALS[self._signal]},
            "options": group_options(self._offered),
        }

    def _check_group(self, action: JsonObject) -> JsonObject:
        assigned = isinstance(action, dict) and action.get("group") == "assigned_half"
        _fields(action, {"type", "group", "exports"} if assigned else {"type", "group"})
        if action["type"] != "check_group":
            raise ValueError("Choose check_group or select_export.")
        group = _string(action["group"], "group")
        if assigned:
            exports = action["exports"]
            if (
                not isinstance(exports, list)
                or not exports
                or not all(isinstance(x, str) for x in exports)
            ):
                raise ValueError("Provide a nonempty list of export IDs for the assigned half.")
            members = frozenset(exports)
            if len(members) != len(exports) or len(members) != len(self._survivors) // 2:
                raise ValueError(
                    "Choose half the current candidates, rounded down, without duplicates."
                )
            if not members.issubset(e.component for e in self._survivors):
                raise ValueError("An assigned export is outside the current candidates.")
        else:
            if group not in self._offered:
                raise ValueError("Choose a group from the current options.")
            members = self._offered[group]
        failed = (
            sum(e.fails(self._batch.request) for e in self._survivors if e.component in members) > 0
        )
        self._survivors = tuple(e for e in self._survivors if (e.component in members) == failed)
        return {"group": group, "checked": len(members), "failed": failed, **self._choices()}
