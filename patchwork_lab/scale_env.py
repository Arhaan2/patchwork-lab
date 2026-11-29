"""Eight observations over a generated tree of 1,000 retention-consumer contracts."""

from __future__ import annotations

import hashlib
import random
from bisect import bisect_right
from functools import lru_cache
from itertools import accumulate

from .consumer_env import LEVELS, MEMBERS, ConsumerEnv, _ConsumerLayout, _source
from .profile_env import PROFILES
from .scenarios import _Policy

SCALE_VERSION = "patchwork-scale-1"
ENDPOINTS = 1000
# Whole-level populations, not per-node fanouts. All three families reserve
# different topologies, while preserving the same eight observation meanings.
_PREFIXES = {
    "train": ((5, 12, 21, 31, 44), (6, 10, 19, 30, 46), (7, 13, 22, 32, 45), (5, 11, 20, 29, 42)),
    "validation": ((6, 13, 24, 37, 48), (7, 12, 20, 35, 43), (5, 14, 22, 33, 46)),
    "test": ((9, 15, 22, 31, 46), (4, 14, 18, 34, 45), (7, 10, 24, 28, 47), (8, 12, 19, 36, 48)),
}
_POINTERS = ("run_id", "active_revision", "configuration_id", "binding_id", "registry_id")
_KEY_PREFIXES = ("run", "revision", "config", "binding", "registry")
_SUMMARIES = {
    "manifest": "The manifest identifies the revision and export profile used for the run.",
    "revision": "The revision identifies its effective configuration snapshot.",
    "configuration": "The configuration gives the export schema and binding.",
    "binding": "The binding identifies a registry, a shared module and the target override slot.",
    "registry": "Use the preferred handler within its inclusive schema range, or the fallback.",
    "handler": "Use the profile rule if its field is retention, or the handler default.",
    "source": "The rule lists its other registered consumers and their effective rule IDs.",
    "consumer": "Each request must be capped at this consumer's declared expectation.",
}
_MASK = 2**32 - 1


def split_for_seed(seed: int) -> str:
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise ValueError("A scale layout needs a nonnegative signed 64-bit seed.")
    if seed < 2000:
        return "train"
    if seed < 2500:
        return "validation"
    if seed < 3000:
        return "test"
    # Independent pilot seeds exercise each family without entering the corpus.
    return ("train", "validation", "test")[(seed - 3000) % 3]


def _entropy(seed, purpose):
    return hashlib.sha256(f"{SCALE_VERSION}/{seed}/{purpose}".encode()).digest()


def layout_signature(seed: int) -> tuple[int, ...]:
    family = _PREFIXES[split_for_seed(seed)]
    prefix = random.Random(_entropy(seed, "shape")).choice(family)
    registries = prefix[-1]
    return (*prefix, registries * 2, registries * 8, ENDPOINTS)


class _Tree:
    """Actual directed edges and parent indices; observations are rendered on demand."""

    def __init__(self, seed):
        self.signature = layout_signature(seed)
        self.starts = tuple(accumulate((1, *self.signature)))
        rng = random.Random(_entropy(seed, "tree"))
        self.children = [range(1, 1 + self.signature[0])]
        self.parents = [-1] + [0] * self.signature[0]
        anchor = rng.randrange(self.signature[0])
        for level, total in enumerate(self.signature[1:], start=1):
            nparents = self.signature[level - 1]
            minimum = {5: 2, 6: 4, 7: 2}.get(level, 1)
            widths = [minimum] * nparents
            extra = total - minimum * nparents
            if level < 5:
                # Guarantee one all-branching path even in the sparsest family.
                widths[anchor] += 1
                extra -= 1
            for _ in range(extra):
                widths[rng.randrange(nparents)] += 1
            first_child = self.starts[level]
            for index, width in enumerate(widths):
                self.children.append(range(first_child, first_child + width))
                self.parents.extend([self.starts[level - 1] + index] * width)
                first_child += width
            if level < 4:
                children = self.children[self.starts[level - 1] + anchor]
                anchor = rng.choice(children) - self.starts[level]
        # All routes are inspectable. The reported run is chosen among routes
        # with at least two actual alternatives at each of the eight decisions.
        viable = set(range(self.starts[4], self.starts[5]))
        self.viable = set(viable)
        for level in reversed(range(4)):
            viable = {
                node
                for node in range(self.starts[level], self.starts[level + 1])
                if len(self.children[node]) >= 2 and any(c in viable for c in self.children[node])
            }
            self.viable.update(viable)


class _ScaleLayout(_ConsumerLayout):
    def __init__(self, seed):
        self.seed = seed
        self.tree = _Tree(seed)
        rng = random.Random(_entropy(seed, "labels"))
        self.salt = rng.getrandbits(64)
        self.multiplier = rng.getrandbits(32) | 1
        self.shift = rng.getrandbits(32)
        self.inverse = pow(self.multiplier, -1, 2**32)
        self.small = rng.randint(6, 40)
        self.large = self.small + rng.randint(7, 35)
        self.request = self.large + rng.randint(1, 39)
        self.records = {}
        self.route = []
        self.expected = dict(zip(MEMBERS, rng.sample((self.small, self.large), k=2), strict=True))
        self.candidates = {"shared": f"module-{self._code(0)}", "local": f"export-{self._code(0)}"}
        self.report = {
            "version": SCALE_VERSION,
            "kind": "export",
            "component": self.candidates["local"],
            "fixture": {"requested_days": self.request},
            "actual": self.large,
            "expected": self.small,
            "source_snapshots": self.tree.signature[6],
            "consumer_endpoints": self.tree.signature[7],
            "investigation_levels": len(LEVELS),
            "summary": f"The export retained a record for {self.large} days. Its contract caps "
            f"retention at {self.small} days.",
            **self._pointer(0, 0),
        }
        # Derive the grading route from the same semantic records that a caller
        # sees. The pair's differing expectation is overlaid on the final record.
        row = self.report
        for level in range(len(LEVELS)):
            if level < 5:
                key = row["selector"]
            elif level == 5:
                schema = self.records[self.route[2]]["export_schema"]
                eligible = row["preferred_min"] <= schema <= row["preferred_max"]
                self.handler = key = "preferred" if eligible else "fallback"
            elif level == 6:
                profile = self.records[self.route[0]]["export_profile"]
                has_rule = {"profile": profile, "field": "retention"} in row["profile_fields"]
                self.rule = "profile" if has_rule else "default"
                key = profile if has_rule else "default"
            else:
                key = next(
                    x["key"] for x in row["links"] if x["effective_rule"] == row["component"]
                )
            component = next(x["component"] for x in row["links"] if x["key"] == key)
            self.route.append(component)
            row = self._base(component)

    def _code(self, number):
        # Odd multiplication permutes all 32-bit indices, including any
        # off-tree effective-rule IDs; record names cannot collide in a layout.
        return f"{(number * self.multiplier + self.shift) & _MASK:08x}"

    def _id(self, number):
        return f"record-{self._code(number)}"

    def _rng(self, node, domain=0):
        return random.Random(self.salt ^ (node << 8) ^ domain)

    def _pointer(self, node, level):
        children = self.tree.children[node]
        links = [
            {"key": f"{_KEY_PREFIXES[level]}-{self._code(c + 20000)}", "component": self._id(c)}
            for c in children
        ]
        # Preserve the possibility of exploring any child. At viable nodes the
        # declared active pointer continues the fully branching run.
        eligible = [i for i, c in enumerate(children) if c in self.tree.viable]
        selected = self._rng(node).choice(eligible or range(len(links)))
        return {
            "selector_name": _POINTERS[level],
            "selector": links[selected]["key"],
            "links": links,
        }

    def _inheritor(self, source):
        return self._rng(source, 1).choice(self.tree.children[source])

    def _consumer_link(self, source, child, inherited):
        rule = source if inherited else child + self.tree.starts[-1]
        return {
            "key": f"consumer-{self._code(child)}",
            "component": self._id(child),
            "effective_rule": self._id(rule),
        }

    def _base(self, component):
        if component in self.records:
            return self.records[component]
        number = int(component.removeprefix("record-"), 16)
        node = ((number - self.shift) * self.inverse) & _MASK
        level = bisect_right(self.tree.starts, node) - 1
        if not 0 <= level < len(LEVELS):
            raise KeyError(component)
        rng = self._rng(node, 2)
        kind = LEVELS[level]
        record = {
            "kind": kind,
            "component": component,
            "selector_name": None,
            "selector": None,
            "links": [],
            "summary": _SUMMARIES[kind],
        }
        if level < 4:
            record.update(self._pointer(node, level + 1))
            if kind == "manifest":
                record["export_profile"] = rng.choice(PROFILES)
            if kind == "configuration":
                record["export_schema"] = rng.randint(6, 14)
            if kind == "binding":
                record["candidates"] = self.candidates
        elif kind == "registry":
            config = self.tree.parents[self.tree.parents[node]]
            schema = self._base(self._id(config))["export_schema"]
            low, high = sorted((schema + rng.randint(-4, 4), schema + rng.randint(-4, 4)))
            record.update(preferred_min=low, preferred_max=high)
            roles = ["preferred", "fallback"]
            rng.shuffle(roles)
            record["links"] = [
                {"key": key, "component": self._id(c)}
                for key, c in zip(roles, self.tree.children[node], strict=True)
            ]
        elif kind == "handler":
            keys = [*PROFILES, "default"]
            rng.shuffle(keys)
            record["links"] = [
                {"key": key, "component": self._id(c)}
                for key, c in zip(keys, self.tree.children[node], strict=True)
            ]
            fields = [
                {"profile": p, "field": rng.choice(("retention", "compression"))} for p in PROFILES
            ]
            rng.shuffle(fields)
            record["profile_fields"] = fields
        elif kind == "source":
            operation = rng.choice(("min", "max"))
            threshold = self.large if operation == "min" else self.small
            inheritor = self._inheritor(node)
            record.update(
                operation=operation,
                threshold=threshold,
                fallback_cap=self.large,
                source=_source(_Policy(operation, threshold), self.large),
                links=[
                    self._consumer_link(node, c, c == inheritor) for c in self.tree.children[node]
                ],
            )
        else:
            source = self.tree.parents[node]
            inherits = self._inheritor(source) == node
            link = self._consumer_link(source, node, inherits)
            cap = self.large if inherits else rng.choice((self.small, self.large))
            record.update(
                consumer=link["key"],
                effective_rule=link["effective_rule"],
                requested_days=self.request,
                expected=cap,
            )
            if not inherits:
                record["override_cap"] = cap
        self.records[component] = record
        return record

    def read(self, component, member):
        record = self._base(component)
        if component == self.route[-1]:
            return {**record, "expected": self.expected[member]}
        return record


@lru_cache(maxsize=4)
def _layout(seed: int) -> _ScaleLayout:
    return _ScaleLayout(seed)


class ScaleEnv(ConsumerEnv):
    """The existing inspect/submit protocol and behavior grader on a wider corpus."""

    _load_layout = staticmethod(_layout)


def audit(seed: int) -> dict:
    """Verify the real adjacency partitions and count terminal identities reached."""
    layout = _layout(seed)
    tree = layout.tree
    parents = range(1)
    for level in range(len(LEVELS)):
        start = cursor = tree.starts[level]
        for p in parents:
            children = tree.children[p]
            if children.start != cursor or len(children) == 0:
                raise ValueError("The layout has overlapping or unreachable children.")
            cursor = children.stop
        if cursor != tree.starts[level + 1]:
            raise ValueError("The layout has unreachable population at a level.")
        parents = range(start, cursor)
    records = [layout.report, *(layout.records[c] for c in layout.route[:-1])]
    return {
        "endpoints": len(parents),
        "signature": list(tree.signature),
        "route": list(layout.route),
        "fanouts": [len(record["links"]) for record in records],
    }
