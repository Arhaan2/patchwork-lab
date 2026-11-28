"""Versioned layouts for streaming repeatable train, validation and test episodes."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from platform import machine, python_implementation, python_version, system

from . import __version__
from .baseline import run_baseline
from .environment import RepairEnv
from .scenarios import GENERATOR_VERSION

CORPUS_VERSION = 1
SPLITS = ("train", "validation", "test")


def _digest(seed: int) -> bytes:
    return hashlib.sha256(f"patchwork-corpus-v{CORPUS_VERSION}/{seed}".encode()).digest()


def specifications(
    start: int = 0,
    count: int = 3000,
    depth: str = "mixed",
    leaves: int = 1000,
    split: str = "all",
) -> Iterator[dict]:
    """Count is the size of the seed window, before filtering by split."""
    if start < 0 or count < 1 or start + count > 2**63:
        raise ValueError("use a positive count and a seed window within [0, 2^63)")
    if depth not in {"mixed", "7", "8"} or not 2 <= leaves <= 4096:
        raise ValueError("depth must be 7, 8 or mixed and leaves must be 2..4096")
    if split not in (*SPLITS, "all"):
        raise ValueError("unknown dataset split")
    for seed in range(start, start + count):
        digest = _digest(seed)
        bucket = int.from_bytes(digest[:4], "big") % 100
        partition = "train" if bucket < 80 else "validation" if bucket < 90 else "test"
        if split == "all" or partition == split:
            yield {
                "corpus_version": CORPUS_VERSION,
                "generator_version": GENERATOR_VERSION,
                "seed": seed,
                "depth": 7 + (digest[4] % 2) if depth == "mixed" else int(depth),
                "leaves": leaves,
                "split": partition,
            }


def json_line(record: dict) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)


def benchmark(specs: Iterable[dict], budget: int = 24) -> dict:
    """Evaluate every listed episode through reset/step, retaining aggregates only."""
    families: Counter[str] = Counter()
    splits: Counter[str] = Counter()
    depths: Counter[int] = Counter()
    actions: Counter[int] = Counter()
    successes = 0
    failures = []
    digest = hashlib.sha256()
    for spec in specs:
        digest.update((json_line(spec) + "\n").encode())
        env = RepairEnv(depth=spec["depth"], leaves=spec["leaves"], budget=budget)
        result = run_baseline(env, seed=spec["seed"], collect_trace=False)
        families[result["initial"]["data"]["family"]] += 1
        splits[spec["split"]] += 1
        depths[spec["depth"]] += 1
        actions[result["steps"]] += 1
        if result["success"]:
            successes += 1
        elif len(failures) < 20:
            failures.append(spec["seed"])
    total = sum(actions.values())
    if not total:
        raise ValueError("this seed window contains no episodes for the selected split")
    return {
        "corpus_version": CORPUS_VERSION,
        "generator_version": GENERATOR_VERSION,
        "policy": "public-contract reference",
        "manifest_sha256": digest.hexdigest(),
        "episodes": total,
        "repairs_verified": successes,
        "unsolved": total - successes,
        "first_unsolved_seeds": failures,
        "action_budget": budget,
        "action_count_histogram": dict(sorted(actions.items())),
        "families": dict(sorted(families.items())),
        "splits": dict(sorted(splits.items())),
        "depths": dict(sorted(depths.items())),
        "runtime": {
            "python": f"{python_implementation()} {python_version()}",
            "platform": system(),
            "architecture": machine(),
            "device": "cpu",
            "package_version": __version__,
        },
    }
