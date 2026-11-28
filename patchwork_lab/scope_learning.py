"""Train a two-decision investigator on the public repair-scope interface."""

from __future__ import annotations

import hashlib

from .corpus import json_line, specifications
from .learning import PolicyRng
from .scenarios import reference_source
from .scope_env import SCOPE_VERSION, ScopeEnv

DEFAULT_LAYOUTS = 1000
POLICY_SEEDS = (17, 61, 109)
EPSILON = 0.25
BUDGET = 2  # One optional inspection and one patch, for every policy.
PROBES = ("skip", "source", "protected", "inherited")
SCOPES = ("shared", "local")
CONTEXTS = (
    "unobserved",
    "source",
    "protected:same",
    "protected:other",
    "inherited:same",
    "inherited:other",
)
POLICIES = ("trained", "untrained", "blind", "shared", "reference")
FORMAT = "patchwork-scope-investigator-v1"


def cases(layouts: int, split: str) -> list[tuple[int, str]]:
    """The corpus split applies to the entire matched layout, including both members."""
    if type(layouts) is not int or not 1 <= layouts <= 100000:
        raise ValueError("layouts must be an integer between 1 and 100000")
    result = []
    for spec in specifications(count=layouts, split=split):
        seed = spec["seed"]
        # Vary which member appears first. The policy sees neither the seed nor the member.
        flipped = hashlib.sha256(f"scope-order/{seed}".encode()).digest()[0] & 1
        result.extend((seed, member) for member in (SCOPES[::-1] if flipped else SCOPES))
    return result


def _signature(episodes: list[tuple[int, str]]) -> str:
    return hashlib.sha256(json_line(episodes).encode()).hexdigest()


def new_table() -> dict:
    # Each cell stores [number of selected actions, sum of return in cents].
    table = {context: [[0, 0] for _ in SCOPES] for context in CONTEXTS}
    table["probe"] = [[0, 0] for _ in PROBES]
    return table


def _choose(row: list[list[int]], rng: PolicyRng | None) -> int:
    if rng is not None and rng.random() < EPSILON:
        return int(rng.random() * len(row))
    return max(range(len(row)), key=lambda i: row[i][1] / row[i][0] if row[i][0] else 0)


def _credit(row: list[list[int]], chosen: int, cents: int) -> None:
    row[chosen][0] += 1
    row[chosen][1] += cents


def _context(record: dict | None, expected: int) -> str:
    if record is None:
        return "unobserved"
    if record["kind"] == "source":
        return "source"
    relation = "same" if record["expected"] == expected else "other"
    return f"{record['kind']}:{relation}"


def run(
    seed: int,
    member: str,
    table: dict,
    *,
    mode: str = "trained",
    rng: PolicyRng | None = None,
    trace: bool = False,
    forced: tuple[int, int] | None = None,
) -> dict:
    """Play one episode and credit only actions selected from public observations."""
    if mode not in POLICIES:
        raise ValueError("unknown scope policy")
    if rng is not None:
        if mode not in {"trained", "blind"} or forced is not None:
            raise ValueError("only learning policies may be updated")
        if next(specifications(start=seed, count=1))["split"] != "train":
            raise ValueError("only training layouts may update a policy")
    env = ScopeEnv(budget=BUDGET)
    initial, _ = env.reset(seed, member)
    report = initial["data"]
    transitions = []

    def step(action: dict) -> tuple[dict, int]:
        obs, reward, terminated, truncated, info = env.step(action)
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
        return obs["data"], round(reward * 100)

    if forced is not None:
        probe = forced[0]
    elif mode == "reference":
        probe = PROBES.index("inherited")
    elif mode == "shared":
        probe = PROBES.index("skip")
    else:
        probe = _choose(table["probe"], rng)
    record = None
    evidence = []
    inspection_cents = 0
    if PROBES[probe] != "skip":
        component = next(r["component"] for r in report["records"] if r["kind"] == PROBES[probe])
        record, inspection_cents = step({"type": "inspect", "component": component})
        evidence.append(component)
    observed_context = _context(record, report["expected"])
    context = "unobserved" if mode == "blind" else observed_context
    if forced is not None:
        edit = forced[1]
    elif mode == "reference":
        edit = SCOPES.index("shared" if record["expected"] == report["expected"] else "local")
    elif mode == "shared":
        edit = SCOPES.index("shared")
    else:
        edit = _choose(table[context], rng)
    scope = SCOPES[edit]
    verdict, terminal_cents = step(
        {
            "type": "submit",
            "component": report["candidates"][scope],
            "source": reference_source("retention", report["expected"]),
            "evidence": evidence,
        }
    )
    if "target_passed" not in verdict:
        raise RuntimeError("the submitted repair did not reach the scope grader")
    if rng is not None:
        _credit(table[context], edit, terminal_cents)
        _credit(table["probe"], probe, inspection_cents + terminal_cents)
    result = {
        "seed": seed,
        "probe": PROBES[probe],
        "context": context,
        "scope": scope,
        "success": verdict["passed"],
        "healthy_siblings": verdict["healthy_siblings"],
        "healthy_regressions": verdict["sibling_regressions"],
        "steps": 1 + len(evidence),
        "inspection_cents": inspection_cents,
        "terminal_cents": terminal_cents,
    }
    if trace:
        result.update(initial=initial, trace=transitions, frames=_frames(initial, transitions))
    return result


def _frames(initial: dict, trace: list[dict]) -> list[dict]:
    frames = []
    titles = {
        "report": "The failure",
        "inspection": "The inspected record",
        "submission": "The repair decision",
    }
    for obs in [initial, *(transition["observation"] for transition in trace)]:
        data, kind = obs["data"], obs["event"]
        frame = {
            "kind": kind,
            "title": titles[kind],
            "body": data["summary"],
            **{
                key: data.get(key)
                for key in (
                    "component",
                    "scope",
                    "source",
                    "expected",
                    "actual",
                    "healthy_siblings",
                    "siblings",
                    "siblings_passed",
                )
            },
            "healthy_regressions": data.get("sibling_regressions"),
        }
        if kind == "submission":
            action = trace[-1]["action"]
            frame.update(component=action["component"], source=action["source"])
        frames.append(frame)
    return frames


def _totals(results: list[dict]) -> dict:
    return {
        "pairs": len(results) // 2,
        "both_repaired": sum(
            a["success"] and b["success"] for a, b in zip(results[::2], results[1::2], strict=True)
        ),
        "episodes": len(results),
        "verified": sum(r["success"] for r in results),
        "healthy_regressions": sum(r["healthy_regressions"] for r in results),
        "healthy_siblings": sum(r["healthy_siblings"] for r in results),
        "inspections": sum(r["steps"] - 1 for r in results),
    }


def fit(*, policy_seed: int = 17, layouts: int = DEFAULT_LAYOUTS) -> dict:
    training = cases(layouts, "train")
    if not training or not cases(layouts, "test"):
        raise ValueError("use a layout window with both training and held-out pairs")
    policies = {}
    for name in ("trained", "blind"):
        table, rng = new_table(), PolicyRng(policy_seed)
        for seed, member in training:
            run(seed, member, table, mode=name, rng=rng)
        policies[name] = table
    return {
        "format": FORMAT,
        "generator_version": SCOPE_VERSION,
        "config": {
            "policy_seed": policy_seed,
            "layouts": layouts,
            "budget": BUDGET,
            "epsilon": EPSILON,
        },
        "training": {"split": "train", "episodes": len(training), "layouts": len(training) // 2},
        "policies": policies,
    }


def _validate(checkpoint: dict) -> None:
    try:
        if checkpoint["format"] != FORMAT or checkpoint["generator_version"] != SCOPE_VERSION:
            raise ValueError("incompatible scope checkpoint format or generator version")
        cfg = checkpoint["config"]
        PolicyRng(cfg["policy_seed"])
        train = cases(cfg["layouts"], "train")
        if cfg["budget"] != BUDGET or cfg["epsilon"] != EPSILON:
            raise ValueError("incompatible scope policy settings")
        meta = checkpoint["training"]
        seen = meta["episodes"]
        if (
            type(seen) is not int
            or not 0 <= seen <= len(train)
            or meta["layouts"] != (seen + 1) // 2
            or meta["split"] != "train"
        ):
            raise ValueError("invalid training prefix")
        if set(checkpoint["policies"]) != {"trained", "blind"}:
            raise ValueError("checkpoint is missing its fitted policy or evidence-masked control")
        for table in checkpoint["policies"].values():
            if set(table) != {"probe", *CONTEXTS}:
                raise ValueError("invalid scope policy rows")
            for key, row in table.items():
                n = len(PROBES) if key == "probe" else len(SCOPES)
                if not isinstance(row, list) or len(row) != n:
                    raise ValueError("invalid scope policy row")
                for index, cell in enumerate(row):
                    if (
                        not isinstance(cell, list)
                        or len(cell) != 2
                        or any(type(x) is not int for x in cell)
                    ):
                        raise ValueError("invalid scope policy cell")
                    visits, cents = cell
                    rewards = cents + (visits if key == "probe" and PROBES[index] != "skip" else 0)
                    if (
                        not 0 <= visits <= seen
                        or abs(rewards) > 100 * visits
                        or (rewards + 100 * visits) % 200
                    ):
                        raise ValueError("invalid scope policy reward sums")
            if (
                sum(c[0] for c in table["probe"]) != seen
                or sum(c[0] for k in CONTEXTS for c in table[k]) != seen
            ):
                raise ValueError("scope policy visits differ from the training prefix")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("invalid scope checkpoint") from exc


def evaluate(checkpoint: dict, *, include_cases: bool = False, split: str = "test") -> dict:
    _validate(checkpoint)
    if split not in ("validation", "test"):
        raise ValueError("frozen evaluation uses validation or test layouts")
    episodes = cases(checkpoint["config"]["layouts"], split)
    if not episodes:
        raise ValueError(f"layout window has no {split} pairs")
    result = {
        "split": split,
        "manifest_sha256": _signature(episodes),
        "policy_seed": checkpoint["config"]["policy_seed"],
        "training_episodes": checkpoint["training"]["episodes"],
        "policies": {},
    }
    if include_cases:
        result["cases"] = []
    for name in POLICIES:
        table = checkpoint["policies"].get(name, new_table())
        runs = [run(seed, member, table, mode=name) for seed, member in episodes]
        result["policies"][name] = _totals(runs)
        if include_cases:
            result["cases"].extend(
                {"policy": name, "member": member, **outcome}
                for (_, member), outcome in zip(episodes, runs, strict=True)
            )
    return result


def replay(checkpoint: dict, seed: int) -> dict:
    _validate(checkpoint)
    return {
        "seed": seed,
        "members": [
            {"member": member, **run(seed, member, checkpoint["policies"]["trained"], trace=True)}
            for member in SCOPES
        ],
    }
