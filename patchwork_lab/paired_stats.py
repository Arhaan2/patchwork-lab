"""Paired group-check savings for two fixed locators on the same layouts."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable

BOOTSTRAP_SEED = 314159
REPLICATES = 10_000


def summarize_checks(pairs: Iterable[tuple[int, int]]) -> dict:
    """Summarize (fallback, halving) costs in manifest order, one row per layout."""
    differences = []
    guarded_total = halving_total = 0
    for guarded, halving in pairs:
        if any(type(cost) is not int or cost < 0 for cost in (guarded, halving)):
            raise ValueError("Check counts must be nonnegative integers.")
        guarded_total += guarded
        halving_total += halving
        differences.append(halving - guarded)
    layouts = len(differences)
    if not layouts:
        raise ValueError("Provide at least one paired layout.")

    # Resampling one difference per draw keeps the locators paired. Both repair
    # agents and both members share the search, so each layout contributes once.
    rng = random.Random(BOOTSTRAP_SEED)
    totals = sorted(sum(rng.choices(differences, k=layouts)) for _ in range(REPLICATES))
    counts = Counter(differences)
    saved = halving_total - guarded_total
    return {
        "layouts": layouts,
        "guarded_checks": guarded_total,
        "halving_checks": halving_total,
        "total_saved": saved,
        "mean_saved": saved / layouts,
        "fewer": sum(n for delta, n in counts.items() if delta > 0),
        "equal": counts[0],
        "more": sum(n for delta, n in counts.items() if delta < 0),
        "delta_histogram": {str(delta): counts[delta] for delta in sorted(counts)},
        "interval": {
            "lower": totals[REPLICATES // 40 - 1] / layouts,
            "upper": totals[39 * REPLICATES // 40 - 1] / layouts,
            "level": 0.95,
            "method": "Percentile bootstrap of mean paired savings in checks per layout",
            "quantiles": "Nearest ranks at 2.5 and 97.5 percent",
            "seed": BOOTSTRAP_SEED,
            "replicates": REPLICATES,
        },
    }
