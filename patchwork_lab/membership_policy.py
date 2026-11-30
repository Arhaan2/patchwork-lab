"""Use frozen batch-clue weights to assign exports to leaves of an exact halving tree."""

from __future__ import annotations

from functools import lru_cache

from .group_choice_env import offered_groups
from .group_choice_study import export_weights
from .localization_study import transition


@lru_cache(maxsize=16)
def slot_depths(size: int) -> tuple[int, ...]:
    """Return leaf depths in slot order for floor-half left, ceiling-half right."""
    if type(size) is not int or size < 1:
        raise ValueError("An export tree needs at least one slot.")
    depths = []

    def visit(count, depth):
        if count == 1:
            depths.append(depth)
            return
        left = count // 2
        visit(left, depth + 1)
        visit(count - left, depth + 1)

    visit(size, 0)
    return tuple(depths)


def ordered_exports(batch, checkpoint):
    """Assign the largest public weights to the shallowest slots once, before any check."""
    return assign_slots(batch["exports"], export_weights(batch, checkpoint))


def assign_slots(exports, weights):
    """Place ranked exports in a balanced tree, breaking ties in manifest order."""
    if len(set(weights.values())) == 1:
        return list(exports)
    depths = slot_depths(len(exports))
    slots = sorted(range(len(exports)), key=depths.__getitem__)
    # Python's stable sort preserves manifest order within each weight or depth.
    ranked = sorted(exports, key=weights.__getitem__, reverse=True)
    order = list(exports)
    for slot, component in zip(slots, ranked, strict=True):
        order[slot] = component
    return order


def chosen_half(order, candidates):
    """Return the tested IDs in assigned slot order for the current surviving exports."""
    current = set(candidates)
    survivors = [component for component in order if component in current]
    if len(survivors) != len(candidates):
        raise ValueError("Candidate membership disagrees with the assigned export tree.")
    return survivors[: len(survivors) // 2]


def locate(env, opening, checkpoint, *, order=None):
    batch = opening["data"]
    if order is None:
        order = ordered_exports(batch, checkpoint)
    cohorts = {group: set(ids) for group, ids in batch["cohorts"].items()}
    view = opening
    checks = []
    while len(candidates := view["data"]["candidates"]) > 1:
        if view["remaining"] < 1:
            raise ValueError("The assigned tree exceeded the available check budget.")
        tested = chosen_half(order, candidates)
        members = frozenset(tested)
        named = offered_groups(candidates, cohorts)
        # Identical groups get the same public action and observation across policies.
        group = next((key for key, subset in named.items() if subset == members), "assigned_half")
        action = {"type": "check_group", "group": group}
        options = view["data"]["options"]
        if group == "assigned_half":
            action["exports"] = tested
            label = "Half selected by the clue-guided tree"
        else:
            label = next(item["label"] for item in options if item["group"] == group)
        step = transition(env, action)
        view = step["observation"]
        if view["event"] != "group_check" or step["terminated"] or step["truncated"]:
            raise ValueError("The assigned half did not receive a public check result.")
        checks.append(
            dict(
                **step,
                before=candidates,
                tested=tested,
                retained=view["data"]["candidates"],
                clue=batch["clue"],
                options=options,
                label=label,
            )
        )
    survivors = view["data"]["candidates"]
    component = survivors[0]
    selected = transition(env, {"type": "select_export", "component": component})
    return dict(
        initial=opening,
        checks=checks,
        selection=selected,
        located=selected["observation"]["event"] == "report",
        export=component,
        remaining=survivors,
    )
