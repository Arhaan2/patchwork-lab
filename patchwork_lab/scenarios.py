"""Versioned, offline policy regressions in a lazily represented component hierarchy."""

from __future__ import annotations

import ast
import hashlib
import operator
import random
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType

GENERATOR_VERSION = "patchwork-1"
FAMILIES = ("retention", "review-age", "evidence-quorum", "label-redaction")

# The same templates drive rendering and grammar recognition. The parser turns a
# recognized expression into a data record; submitted Python is never executed.
_FORMS = {
    "retention": {
        "min": 'min(sample["requested_days"], parameter)',
        "max": 'max(sample["requested_days"], parameter)',
    },
    "review-age": {op: f'sample["age_days"] {op} parameter' for op in ("<=", "<", ">=", ">", "==")},
    "evidence-quorum": {
        op: f'sum(sample["attestations"]) {op} parameter' for op in (">=", ">", "<=", "<", "==")
    },
    "label-redaction": {
        op: f'"[withheld]" if sample["classification"] {op} parameter else sample["label"]'
        for op in (">=", ">", "<=", "<", "==")
    },
}
_CANONICAL = {
    "retention": "min",
    "review-age": "<=",
    "evidence-quorum": ">=",
    "label-redaction": ">=",
}
_CONTRACTS = {
    "retention": "Return the requested retention in days, capped at {n} days.",
    "review-age": "A review is current through day {n}, inclusive. Return a boolean.",
    "evidence-quorum": "Return true if at least {n} attestations in the batch are true.",
    "label-redaction": 'Return "[withheld]" at or above class {n}. Otherwise keep the label.',
}
_RANGES = {
    "retention": (5, 120),
    "review-age": (3, 90),
    "evidence-quorum": (2, 6),
    "label-redaction": (2, 7),
}
_COMPARE = {
    "<=": operator.le,
    "<": operator.lt,
    ">=": operator.ge,
    ">": operator.gt,
    "==": operator.eq,
}


@dataclass(frozen=True)
class _Policy:
    operation: str
    argument: int | str | bool


def _render(family: str, policy: _Policy) -> str:
    if policy.operation == "constant":
        expr = repr(policy.argument)
    else:
        expr = _FORMS[family][policy.operation].replace("parameter", str(policy.argument))
    return f"def apply_policy(sample):\n    return {expr}\n"


def reference_source(family: str, parameter: int) -> str:
    """Render a repair from a published contract, independent of episode state."""
    if (
        not isinstance(family, str)
        or family not in _CANONICAL
        or type(parameter) is not int
        or not 0 <= parameter <= 366
    ):
        raise ValueError("Unknown family or invalid policy parameter.")
    return _render(family, _Policy(_CANONICAL[family], parameter))


@cache
def _grammar(family: str) -> dict[str, str]:
    return {
        ast.dump(ast.parse(expression, mode="eval").body): operation
        for operation, expression in _FORMS[family].items()
    }


def _header(fn: ast.FunctionDef) -> str:
    fn.body = []
    return ast.dump(fn)


_HEADER = _header(ast.parse("def apply_policy(sample): pass").body[0])
_INVALID = "Use one apply_policy(sample) function and a supported return expression."


class _Parameterize(ast.NodeTransformer):
    """Replace integer literals with the grammar's sole parameter slot."""

    def __init__(self):
        self.values = []

    def visit_Constant(self, node: ast.Constant):
        if type(node.value) is int:
            self.values.append(node.value)
            return ast.Name(id="parameter", ctx=ast.Load())
        return node


def _parse(family: str, source: str) -> _Policy:
    if not isinstance(source, str) or len(source) > 2048:
        raise ValueError("Submit at most 2048 characters of policy source.")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, UnicodeError) as exc:
        raise ValueError("Invalid policy source.") from exc
    if sum(1 for _ in ast.walk(tree)) > 64:
        raise ValueError(_INVALID)
    match tree.body:
        case [ast.FunctionDef(body=[ast.Return(value=expr)]) as fn] if _header(fn) == _HEADER:
            pass
        case _:
            raise ValueError(_INVALID)
    if expr is None:
        raise ValueError(_INVALID)
    if isinstance(expr, ast.Constant):
        value = expr.value
        if (
            (family == "retention" and type(value) is int and 0 <= value <= 366)
            or (family in {"review-age", "evidence-quorum"} and type(value) is bool)
            or (family == "label-redaction" and isinstance(value, str) and len(value) <= 64)
        ):
            return _Policy("constant", value)
        raise ValueError(_INVALID)
    slots = _Parameterize()
    normalized = slots.visit(expr)
    operation = _grammar(family).get(ast.dump(normalized))
    if operation is None or len(slots.values) != 1 or not 0 <= slots.values[0] <= 366:
        raise ValueError(_INVALID)
    return _Policy(operation, slots.values[0])


def _evaluate(family: str, policy: _Policy, sample: dict):
    op, n = policy.operation, policy.argument
    if op == "constant":
        return n
    if family == "retention":
        return (min if op == "min" else max)(sample["requested_days"], n)
    if family == "review-age":
        return _COMPARE[op](sample["age_days"], n)
    if family == "evidence-quorum":
        return _COMPARE[op](sum(sample["attestations"]), n)
    return "[withheld]" if _COMPARE[op](sample["classification"], n) else sample["label"]


def _fixtures(family: str, n: int, salt: int) -> list[dict]:
    # Witnesses on both sides, including equality, plus unrelated valid data
    # (e.g. a mixed batch must count attestations rather than use its length).
    rng = random.Random(salt + n)
    counts = sorted({0, 1, n - 1, n, n + 1, n + 2, n + 5, rng.randint(0, n + 9)})
    if family == "retention":
        return [{"requested_days": k} for k in counts]
    if family == "review-age":
        return [{"age_days": k} for k in counts]
    if family == "label-redaction":
        return [
            {"classification": k, "label": f"fixture-{rng.randrange(1000000):06d}"} for k in counts
        ]
    result = []
    for k in counts:
        attestations = [True] * k + [False] * rng.randint(1, 5)
        rng.shuffle(attestations)
        result.append({"attestations": attestations})
    return result


_Node = tuple[int, int]


@dataclass(frozen=True)
class _Hierarchy:
    names: tuple[str, ...]
    widths: tuple[int, ...]
    offset: int
    stride: int
    inverse: int

    def key(self, node: _Node) -> str:
        level, position = node
        token = (position * self.stride + self.offset + 349 * level) % 8192
        return f"{self.names[level]}-{token:04x}"

    def node(self, key: str) -> _Node:
        if not isinstance(key, str) or len(key) > 32:
            raise ValueError("Unknown component.")
        try:
            name, encoded = key.split("-")
            level = self.names.index(name)
            position = ((int(encoded, 16) - self.offset - 349 * level) * self.inverse) % 8192
        except ValueError:
            raise ValueError("Unknown component.") from None
        node = (level, position)
        if position >= self.widths[level] or self.key(node) != key:
            raise ValueError("Unknown component.")
        return node

    def parent(self, node: _Node) -> _Node | None:
        level, position = node
        if level == 0:
            return None
        return level - 1, position * self.widths[level - 1] // self.widths[level]

    def children(self, node: _Node):
        level, position = node
        if level + 1 == len(self.names):
            return
        count, next_count = self.widths[level : level + 2]
        first = (position * next_count + count - 1) // count
        limit = ((position + 1) * next_count + count - 1) // count
        for index in range(first, limit):
            yield (level + 1, index)

    def lineage(self, node: _Node):
        while node is not None:
            yield node
            node = self.parent(node)


class Scenario:
    """Read-only simulation. Candidate patches are passed by value to checks."""

    def __init__(
        self, *, seed, hierarchy, family, published_leaf, contracts, fault, mutation, salt
    ):
        self._seed = seed
        self._tree = hierarchy
        self._family = family
        self._published_leaf = published_leaf
        self._contracts = MappingProxyType(contracts)
        self._fault = fault
        self._mutation = mutation
        self._salt = salt
        canonical = self._expected(fault)
        self._fixture = next(
            fixture
            for fixture in _fixtures(family, canonical.argument, salt)
            if _evaluate(family, canonical, fixture) != _evaluate(family, mutation, fixture)
        )

    def _owner(self, node: _Node) -> _Node:
        return next(
            ancestor for ancestor in self._tree.lineage(node) if ancestor in self._contracts
        )

    def _expected(self, owner: _Node) -> _Policy:
        return _Policy(_CANONICAL[self._family], self._contracts[owner])

    def _local(self, owner: _Node) -> _Policy:
        return self._mutation if owner == self._fault else self._expected(owner)

    def _actual(self, node: _Node, edit: tuple[_Node, _Policy] | None) -> _Policy:
        for ancestor in self._tree.lineage(node):
            if edit is not None and ancestor == edit[0]:
                return edit[1]
            if ancestor in self._contracts:
                return self._local(ancestor)
        raise RuntimeError("Missing workspace policy.")

    def inspect(self, component: str) -> dict:
        node = self._tree.node(component)
        parent = self._tree.parent(node)
        contract = None
        source = None
        if node in self._contracts:
            parameter = self._contracts[node]
            contract = {
                "family": self._family,
                "parameter": parameter,
                "description": _CONTRACTS[self._family].format(n=parameter),
            }
            source = _render(self._family, self._local(node))
        return {
            "component": component,
            "parent": self._tree.key(parent) if parent is not None else None,
            "children": [self._tree.key(child) for child in self._tree.children(node)],
            "source": source,
            "contract": contract,
        }

    def check(self, component: str, replacement: tuple[str, str] | None = None) -> dict:
        node = self._tree.node(component)
        edit = None
        if replacement is not None:
            if not isinstance(replacement, (tuple, list)) or len(replacement) != 2:
                raise ValueError("A replacement contains one component and its source.")
            edit = self._tree.node(replacement[0]), _parse(self._family, replacement[1])
        expected = _evaluate(self._family, self._expected(self._owner(node)), self._fixture)
        actual = _evaluate(self._family, self._actual(node, edit), self._fixture)
        fixture = {k: v.copy() if isinstance(v, list) else v for k, v in self._fixture.items()}
        return {
            "passed": actual == expected,
            "expected": expected,
            "actual": actual,
            "fixture": fixture,
        }

    def report(self) -> dict:
        key = self._tree.key(self._published_leaf)
        check = self.check(key)
        return {
            "version": GENERATOR_VERSION,
            "seed": self._seed,
            "depth": len(self._tree.widths),
            "leaves": self._tree.widths[-1],
            "family": self._family,
            "component": key,
            "fixture": check["fixture"],
            "expected": check["expected"],
            "actual": check["actual"],
            "summary": f"The {self._family} contract check failed at {key}.",
        }

    def grade(self, component: str, source: str) -> dict:
        node = self._tree.node(component)
        edit = node, _parse(self._family, source)
        failures = 0
        checks = 0
        # Every unchanged descendant inherits both policies from one of these
        # boundaries. Exercising the boundaries covers all behavior groups,
        # including a new local override on a component without a policy.
        for index, boundary in enumerate(dict.fromkeys([*self._contracts, node])):
            expected = self._expected(self._owner(boundary))
            actual = self._actual(boundary, edit)
            for fixture in _fixtures(
                self._family, expected.argument, self._salt + 731 * (index + 1)
            ):
                checks += 1
                failures += _evaluate(self._family, expected, fixture) != _evaluate(
                    self._family, actual, fixture
                )
        return {"passed": failures == 0, "checks": checks, "failures": failures}


def generate(seed: int, depth: int = 8, leaves: int = 1000) -> Scenario:
    if type(seed) is not int or not -(2**63) <= seed < 2**63:
        raise ValueError("Seed must be a signed 64-bit integer.")
    if type(depth) is not int or depth not in (7, 8):
        raise ValueError("Depth must be 7 or 8.")
    if type(leaves) is not int or not 2 <= leaves <= 4096:
        raise ValueError("Leaf count must be between 2 and 4096.")
    digest = hashlib.sha256(f"{GENERATOR_VERSION}/{seed}/{depth}/{leaves}".encode()).digest()
    rng = random.Random(int.from_bytes(digest, "big"))
    family = rng.choice(FAMILIES)
    widths = [leaves]
    for _ in range(depth - 2):
        fanout = rng.choice((2, 2, 3, 3, 4))
        widths.append((widths[-1] + fanout - 1) // fanout)
    widths.append(1)
    names = ("workspace", "division", "portfolio", "service", "package", "group", "unit")[
        : depth - 1
    ]
    stride = rng.randrange(1, 8192, 2)
    tree = _Hierarchy(
        (*names, "component"),
        tuple(reversed(widths)),
        rng.randrange(8192),
        stride,
        pow(stride, -1, 8192),
    )
    leaf = depth - 1, rng.randrange(leaves)
    lineage = list(tree.lineage(leaf))
    fault = rng.choice(lineage[1:])
    low, high = _RANGES[family]
    contracts = {(0, 0): rng.randint(low, high)}
    for level, width in enumerate(tree.widths[1:-1], 1):
        for position in rng.sample(range(width), min(width, rng.randint(2, 6))):
            candidate = level, position
            if level <= fault[0] or candidate not in lineage:
                contracts[candidate] = rng.randint(low, high)
    parameter = contracts[fault] = rng.randint(low, high)
    if rng.randrange(2):
        mutation = _Policy(_CANONICAL[family], parameter + rng.choice((-1, 1)))
    else:
        other = rng.choice([op for op in _FORMS[family] if op != _CANONICAL[family]])
        mutation = _Policy(other, parameter)
    return Scenario(
        seed=seed,
        hierarchy=tree,
        family=family,
        published_leaf=leaf,
        contracts=contracts,
        fault=fault,
        mutation=mutation,
        salt=rng.getrandbits(48),
    )
