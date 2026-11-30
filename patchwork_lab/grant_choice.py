"""Fit bounded group sizes using local endpoint calls and the public export contract."""

import json
from pathlib import Path

from . import grant_localize, grant_repo

TRAIN = range(43000, 43064)
DENOMINATORS = (2, 3, 4, 6, 8)
CHECKPOINT = Path("benchmarks/grant-choice-locator.json")
ARMS = ("halving", "manifest", "learned")


def split_size(count, remaining, denominator):
    """Clamp the proposed prefix so both possible answers fit the remaining checks."""
    if remaining < 1 or not 1 < count <= 1 << remaining:
        raise ValueError("candidate set cannot be split within the remaining budget")
    capacity = 1 << (remaining - 1)
    lower = max(1, count - capacity)
    upper = min(count - 1, capacity)
    return max(lower, min(upper, count // denominator))


def search(audit, arm, denominator, *, recording=None):
    candidates = audit.routes if arm == "halving" else audit.partner_routes
    initial_count = len(candidates)
    while len(candidates) > 1:
        size = split_size(len(candidates), audit.remaining, denominator)
        checked = candidates[:size]
        mismatch = audit.check(checked)
        retained = checked if mismatch else candidates[size:]
        if recording is not None:
            recording.append(
                {
                    "before": len(candidates),
                    "after": len(retained),
                    "members": list(checked),
                    "membership": "all routes"
                    if arm == "halving"
                    else "partner-enabled manifest routes",
                }
            )
        candidates = retained
    if candidates:
        audit.select(candidates[0])
    return initial_count


def train(seeds=TRAIN):
    """Fit one shared locator by executing every candidate policy on matched training incidents."""
    seeds = tuple(seeds)
    if not seeds or len(set(seeds)) != len(seeds) or not set(seeds) <= set(TRAIN):
        raise ValueError("expected unique locator training seeds in the declared training split")
    scores = {
        d: {"denominator": d, "located": 0, "endpoint_executions": 0, "group_checks": 0}
        for d in DENOMINATORS
    }
    for seed in seeds:
        for member in ("a", "b"):
            case = grant_repo.generate(seed, member, split="train")
            for d, score in scores.items():
                audit = grant_localize.GroupAudit(
                    case.routes, case.audit_exports, budget=10, partner_routes=case.partner_routes
                )
                search(audit, "learned", d)
                score["located"] += audit.selected == case.reported_route
                score["endpoint_executions"] += sum(step["checked"] for step in audit.steps)
                score["group_checks"] += len(audit.steps)
    winner = min(
        scores.values(), key=lambda s: (-s["located"], s["endpoint_executions"], s["denominator"])
    )
    return {
        "version": 1,
        "denominator": winner["denominator"],
        "pairs": len(seeds),
        "episodes": len(seeds) * 2,
        "seeds": list(seeds),
        "candidates": list(scores.values()),
    }


def load_model(root):
    model = json.loads((Path(root) / CHECKPOINT).read_bytes())
    if model["version"] != 1 or model["denominator"] not in DENOMINATORS:
        raise ValueError("invalid group-choice checkpoint")
    return model


def _denominator(arm, model):
    if arm not in ARMS:
        raise ValueError("unknown group-choice arm")
    return model["denominator"] if arm == "learned" else 2


def episode(checkpoint, seed, member, arm, locator_model, *, endpoint_count=1000, group_budget=10):
    denominator = _denominator(arm, locator_model)
    groups = []
    info = {}

    def locate(audit):
        count = search(audit, arm, denominator, recording=groups)
        info["manifest_reads"] = int(arm != "halving")
        if arm != "halving":
            info["manifest_eligible"] = count

    ep = grant_localize.rollout(
        checkpoint,
        seed,
        member,
        "unnamed",
        locator=locate,
        endpoint_count=endpoint_count,
        group_budget=group_budget,
    )
    for step, group in zip(ep["group_steps"], groups, strict=True):
        step.update(group)
    ep.update(info, arm=arm)
    return ep


def certify(case, arm, model, group_budget):
    """Exercise both results of each split; every possible route must reach its own singleton."""
    denominator = _denominator(arm, model)
    inventory = case.routes if arm == "halving" else case.partner_routes
    frontier = [(inventory, 0)]
    visited = set()
    maximum = 0
    while frontier:
        candidates, depth = frontier.pop()
        if len(candidates) == 1:
            if candidates[0] in visited:
                raise ValueError("duplicated leaf")
            visited.add(candidates[0])
            maximum = max(depth, maximum)
            continue
        k = split_size(len(candidates), group_budget - depth, denominator)
        frontier.extend(((candidates[:k], depth + 1), (candidates[k:], depth + 1)))
    if visited != set(inventory):
        raise ValueError("incomplete endpoint coverage")
    return {"positions": len(visited), "max_checks": maximum}
