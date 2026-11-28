"""Learn a budgeted investigation and two repair decisions from episode return."""

from __future__ import annotations

import hashlib
from itertools import batched

from .corpus import json_line, specifications
from .learning import PolicyRng
from .trace_env import BUDGET, MEMBERS, TRACE_VERSION, TraceEnv

DEFAULT_LAYOUTS = 1000
EPSILON = 0.2
WARMUP = 256
SEEDS = (17, 61, 109)
FORMAT = "patchwork-trace-policy-v1"
SCOPES = ("shared", "local")
EDITS = ("threshold", "bound")
PLANS = (("catalog", "source"), ("sibling", "catalog"), ("sibling", "source"))
ROWS = {
    "export": 2,
    "configuration": 2,
    "records": len(PLANS),
    "owner:unread": 2,
    "owner:same": 2,
    "owner:different": 2,
    "edit:unread": 2,
    "edit:min": 2,
    "edit:max": 2,
}
MODES = ("trained", "untrained", "no_owner_evidence", "no_source_evidence", "reference")


def cases(layouts: int, split: str) -> list[tuple[int, str]]:
    if type(layouts) is not int or not 1 <= layouts <= 100000:
        raise ValueError("layouts must be in 1..100000")
    episodes = []
    for case in specifications(count=layouts, split=split):
        seed = case["seed"]
        order = sorted(
            MEMBERS, key=lambda m: hashlib.sha256(f"quartet/{seed}/{m}".encode()).digest()
        )
        episodes.extend((seed, m) for m in order)
    return episodes


def empty() -> dict:
    return {key: [[0, 0] for _ in range(n)] for key, n in ROWS.items()}


def _greedy(row: list[list[int]]) -> int:
    return max(range(len(row)), key=lambda i: row[i][1] / row[i][0] if row[i][0] else 0)


def run(
    seed: int,
    member: str,
    table: dict,
    *,
    mode="trained",
    rng: PolicyRng | None = None,
    seen=0,
    trace=False,
    forced: tuple[int, ...] | None = None,
) -> dict:
    """Only the evaluator supplies the quartet member; choose() never receives it."""
    if mode not in MODES:
        raise ValueError("unknown investigator mode")
    if rng is not None and (
        mode != "trained"
        or forced is not None
        or next(specifications(start=seed, count=1))["split"] != "train"
    ):
        raise ValueError("updates require a live training episode")
    env = TraceEnv(budget=BUDGET)
    initial, _ = env.reset(seed, member=member)
    report = initial["data"]
    evidence = []
    choices = []
    transitions = []
    cost = 0

    def step(action):
        nonlocal cost
        obs, reward, terminated, truncated, info = env.step(action)
        cents = round(reward * 100)
        cost += cents
        if trace:
            transitions.append(
                dict(
                    action=action,
                    observation=obs,
                    reward=reward,
                    terminated=terminated,
                    truncated=truncated,
                    info=info,
                )
            )
        return obs["data"], cents

    def read(record, role):
        component = next(link["component"] for link in record["links"] if link["role"] == role)
        observation, _ = step({"type": "inspect", "component": component})
        evidence.append(component)
        return observation

    def choose(key, scripted):
        row = table[key]
        if forced is not None:
            index = forced[len(choices)]
        elif mode == "reference":
            index = scripted
        elif rng is not None and rng.random() < (1 if seen < WARMUP else EPSILON):
            index = int(rng.random() * len(row))
        else:
            index = _greedy(row)
        choices.append((key, index))
        return index

    # The policy decides whether to investigate each side branch. Link lookup and
    # returning to the last discovered live reference are mechanical navigation.
    if choose("export", 0):
        read(report, "archive")
    config = read(report, "configuration")
    if choose("configuration", 0):
        read(config, "audit")
    binding = read(config, "binding")
    plan = choose("records", 2)
    inspected = {}
    for role in PLANS[plan][: BUDGET - 1 - len(evidence)]:
        inspected[role] = read(binding, role)
    sibling = inspected.get("sibling")
    src = inspected.get("source")
    owner_cue = (
        "unread"
        if sibling is None or mode == "no_owner_evidence"
        else ("same" if sibling["expected"] == report["expected"] else "different")
    )
    edit_cue = "unread" if src is None or mode == "no_source_evidence" else src["operation"]
    scope = SCOPES[choose("owner:" + owner_cue, int(owner_cue == "different"))]
    edit = EDITS[choose("edit:" + edit_cue, int(edit_cue == "max"))]
    component = binding["candidates"][scope]
    verdict, terminal = step(dict(type="submit", component=component, edit=edit, evidence=evidence))
    if rng is not None:
        for key, index in choices:
            cell = table[key][index]
            cell[0] += 1
            cell[1] += cost if key in ("export", "configuration", "records") else terminal
    result = {
        "member": member,
        "seed": seed,
        "scope": scope,
        "edit": edit,
        "success": verdict["passed"],
        "wrong_owner": int(not verdict["scope_correct"]),
        "wrong_edit": int(not verdict["edit_correct"]),
        "unsupported_evidence": int(not verdict["evidence_complete"]),
        "healthy_regressions": verdict["sibling_regressions"],
        "healthy_siblings": verdict["healthy_siblings"],
        "steps": len(evidence) + 1,
        "owner_cue": owner_cue,
        "edit_cue": edit_cue,
        "decisions": [i for _, i in choices],
        "terminal_cents": terminal,
        "return_cents": cost,
    }
    if trace:
        result["initial"], result["trace"] = initial, transitions
        result["frames"] = _frames(initial, transitions, scope, edit, sibling, src)
    return result


def _frames(initial, transitions, scope, edit, sibling, src) -> list[dict]:
    report = initial["data"]
    frames = [
        dict(
            kind="report",
            title="Failed retention check",
            body=report["summary"],
            component=report["component"],
            record=initial,
        )
    ]
    for transition in transitions[:-1]:
        data = transition["observation"]["data"]
        frames.append(
            dict(
                kind="inspection",
                title="Inspect " + data["kind"],
                body=data["summary"],
                component=data["component"],
                role=data["kind"],
                record=transition,
            )
        )
    terminal = transitions[-1]
    action = terminal["action"]
    verdict = terminal["observation"]["data"]
    evidence = action["evidence"]
    owner_body = (
        f"The sibling requires {sibling['expected']} days. The reported component requires "
        f"{report['expected']} days."
        if sibling
        else "The investigator did not inspect the sibling contract."
    )
    source_body = (
        f"The inspected source uses {src['operation']} with a threshold of {src['threshold']} days."
        if src
        else "The investigator did not inspect the policy source."
    )
    frames.append(
        dict(
            kind="owner",
            title="Choose the repair owner",
            body=owner_body,
            scope=scope,
            component=action["component"],
            evidence=[sibling["component"]] if sibling else [],
            record={"component": action["component"], "scope": scope},
        )
    )
    frames.append(
        dict(
            kind="edit",
            title="Choose the source edit",
            body=source_body,
            edit=edit,
            component=action["component"],
            evidence=[src["component"]] if src else [],
            source_before=src["source"] if src else None,
            source_after=verdict["source_after"] if src else None,
            record=action,
        )
    )
    frames.append(
        dict(
            kind="verdict",
            title="Grade the submitted repair",
            body=verdict["summary"],
            source_before=verdict["source_before"],
            source_after=verdict["source_after"],
            scope=scope,
            edit=edit,
            component=action["component"],
            evidence=evidence,
            record=terminal,
        )
    )
    return frames


def fit(*, policy_seed=17, layouts=DEFAULT_LAYOUTS, episodes: int | None = None) -> dict:
    training = cases(layouts, "train")
    if not training or not cases(layouts, "test"):
        raise ValueError("the layout window must include training and test systems")
    if episodes is None:
        episodes = len(training)
    if type(episodes) is not int or not 0 <= episodes <= len(training):
        raise ValueError("episodes must select a prefix of the training split")
    table, rng = empty(), PolicyRng(policy_seed)
    for i, (seed, member) in enumerate(training[:episodes]):
        run(seed, member, table, rng=rng, seen=i)
    return {
        "format": FORMAT,
        "generator_version": TRACE_VERSION,
        "config": {
            "layouts": layouts,
            "policy_seed": policy_seed,
            "budget": BUDGET,
            "epsilon": EPSILON,
            "warmup": WARMUP,
        },
        "training": {"episodes": episodes, "layouts": (episodes + 3) // 4, "split": "train"},
        "policy": table,
    }


def _validate(model) -> None:
    try:
        if model["format"] != FORMAT or model["generator_version"] != TRACE_VERSION:
            raise ValueError("incompatible trace checkpoint")
        cfg, table, training = model["config"], model["policy"], model["training"]
        PolicyRng(cfg["policy_seed"])
        if (cfg["budget"], cfg["epsilon"], cfg["warmup"]) != (BUDGET, EPSILON, WARMUP):
            raise ValueError("incompatible checkpoint configuration")
        seen = training["episodes"]
        if (
            type(seen) is not int
            or not 0 <= seen <= len(cases(cfg["layouts"], "train"))
            or training["layouts"] != (seen + 3) // 4
            or training["split"] != "train"
        ):
            raise ValueError("invalid training prefix")
        if set(table) != set(ROWS):
            raise ValueError("invalid policy rows")
        for key, n in ROWS.items():
            row = table[key]
            if not isinstance(row, list) or len(row) != n:
                raise ValueError("invalid policy row")
            for cell in row:
                if (
                    not isinstance(cell, list)
                    or len(cell) != 2
                    or any(type(x) is not int for x in cell)
                ):
                    raise ValueError("invalid policy cell")
                visits, reward = cell
                # Each completed trial spends its four inspection slots. Navigation
                # rows include that cost, and decision rows receive terminal reward.
                if key in ("export", "configuration", "records"):
                    reward += visits * (BUDGET - 1)
                if (
                    not 0 <= visits <= seen
                    or abs(reward) > 100 * visits
                    or (reward + 100 * visits) % 200
                ):
                    raise ValueError("invalid policy reward")
        visits = {k: sum(cell[0] for cell in row) for k, row in table.items()}
        for group in (
            ["export"],
            ["configuration"],
            ["records"],
            [k for k in ROWS if k.startswith("owner:")],
            [k for k in ROWS if k.startswith("edit:")],
        ):
            if sum(visits[key] for key in group) != seen:
                raise ValueError("policy visit counts do not match training")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("invalid trace checkpoint") from exc


def totals(results):
    per_case = {member: {"verified": 0, "episodes": 0} for member in MEMBERS}
    for result in results:
        entry = per_case[result["member"]]
        entry["verified"] += result["success"]
        entry["episodes"] += 1
    fields = (
        "wrong_owner",
        "wrong_edit",
        "unsupported_evidence",
        "healthy_siblings",
        "healthy_regressions",
    )
    return {
        "layouts": len(results) // 4,
        "all_four": sum(all(r["success"] for r in group) for group in batched(results, 4)),
        "episodes": len(results),
        "verified": sum(r["success"] for r in results),
        **{key: sum(r[key] for r in results) for key in fields},
        "per_case": per_case,
    }


def evaluate(model, *, include_cases=False, split="test"):
    _validate(model)
    if split not in ("test", "validation"):
        raise ValueError("frozen evaluation requires test or validation")
    episodes = cases(model["config"]["layouts"], split)
    if not episodes:
        raise ValueError("empty evaluation split")
    result = {
        "split": split,
        "manifest_sha256": hashlib.sha256(json_line(episodes).encode()).hexdigest(),
        "policy_seed": model["config"]["policy_seed"],
        "training_episodes": model["training"]["episodes"],
        "policies": {},
    }
    for mode in MODES:
        table = empty() if mode == "untrained" else model["policy"]
        outcomes = [run(seed, member, table, mode=mode) for seed, member in episodes]
        result["policies"][mode] = totals(outcomes)
        if include_cases:
            result.setdefault("cases", []).extend({"policy": mode, **r} for r in outcomes)
    return result


def replay(model, seed: int):
    _validate(model)
    return {
        "seed": seed,
        "members": [run(seed, member, model["policy"], trace=True) for member in MEMBERS],
    }
