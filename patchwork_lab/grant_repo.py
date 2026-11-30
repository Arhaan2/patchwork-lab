"""Runnable local export repositories for the paired missing-grant source repair pilot."""

from __future__ import annotations

import ast
import json
import random
from functools import lru_cache
from pathlib import Path
from types import ModuleType

ENDPOINTS = 1000
GROUPS = 40
PER_GROUP = ENDPOINTS // GROUPS
DEFAULT_BUDGET = 24
LOADER = "current_partners"
EXPORTER = "export_rows"
BODIES = {
    LOADER: (
        "return frozenset()",
        "return frozenset(partner for partner, active in entries if active)",
    ),
    EXPORTER: (
        "return [row for row in rows if row[1] == requester]",
        "return [row for row in rows if row[1] == requester or row[1] in partners]",
    ),
}
PARAMS = {
    LOADER: "entries",
    EXPORTER: "rows, requester, partners",
    "deliver": "rows, requester, entries",
}
RUNNER = '''"""Run any generated endpoint offline with the incident sample."""
import argparse
import importlib
import json
import pkgutil

from app import routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", nargs="?")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    registry = {}
    for info in pkgutil.iter_modules(routes.__path__, routes.__name__ + "."):
        module = importlib.import_module(info.name)
        for name, fn in vars(module).items():
            if name.startswith("handle_"):
                registry[fn.__doc__] = fn
    if args.list:
        print("\\n".join(sorted(registry)))
        return
    if args.route not in registry:
        parser.error("choose a route from --list")
    rows = [("own", "orchard"), ("partner", "willow"), ("other", "grove")]
    result = registry[args.route](rows, "orchard", [("willow", True)])
    print(json.dumps([row[0] for row in result]))


if __name__ == "__main__":
    main()
'''


def _leaf(name, inclusive):
    return f"def {name}({PARAMS[name]}):\n    {BODIES[name][int(inclusive)]}\n"


def _path(module):
    return module.replace(".", "/") + ".py"


def _wrapper(name, callee_module, callee, params):
    return (
        f"def {name}({params}):\n"
        f"    from {callee_module} import {callee}\n"
        f"    return {callee}({params})\n"
    )


def _public_fixture():
    return (
        [("own", "orchard"), ("partner", "willow"), ("other", "grove")],
        "orchard",
        [("willow", True)],
    )


@lru_cache(maxsize=2048)
def _compile(source, path):
    return compile(source, path, "exec", dont_inherit=True)


class _Runtime:
    """Isolated in-process imports for generator-owned source and bounded leaf edits."""

    def __init__(self, files, changes):
        self.files = files
        self.changes = changes
        self.modules = {}

    def load(self, name, *args):
        if name not in self.modules:
            path = _path(name)
            source = self.changes[path] if path in self.changes else self.files[path]
            module = ModuleType(name)
            module.__dict__["__builtins__"] = {
                "__import__": self.load,
                "frozenset": frozenset,
            }
            self.modules[name] = module
            # Source is generated locally; every replacement passes _valid_leaf_edit.
            exec(_compile(source, path), module.__dict__)  # noqa: S102
        return self.modules[name]

    def call(self, target, rows, requester, entries):
        module, symbol = target
        return getattr(self.load(module), symbol)(rows, requester, entries)


def _valid_leaf_edit(name, source):
    """Validate a bounded row-selection expression independently of its expected behavior."""
    if len(source) > 1200 or not source.startswith(f"def {name}({PARAMS[name]}):\n"):
        return False
    try:
        module = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return False
    if len(module.body) != 1 or len(list(ast.walk(module))) > 90:
        return False
    function = module.body[0]
    if not isinstance(function, ast.FunctionDef) or len(function.body) != 1:
        return False
    statement = function.body[0]
    if not isinstance(statement, ast.Return):
        return False
    expr = statement.value
    if name == LOADER:
        if not (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "frozenset"
            and not expr.keywords
        ):
            return False
        if not expr.args:
            return True
        if len(expr.args) != 1 or not isinstance(expr.args[0], ast.GeneratorExp):
            return False
        expr = expr.args[0]
    elif not isinstance(expr, ast.ListComp):
        return False
    if len(expr.generators) != 1 or not isinstance(expr.elt, ast.Name):
        return False
    loop = expr.generators[0]
    if not isinstance(loop.iter, ast.Name) or loop.is_async:
        return False
    if name == LOADER:
        if loop.iter.id != "entries" or not isinstance(loop.target, ast.Tuple):
            return False
        items = loop.target.elts
        if len(items) != 2 or not all(isinstance(x, ast.Name) for x in items):
            return False
        names = {x.id for x in items}
        if len(names) != 2 or expr.elt.id != items[0].id:
            return False
        row_var = None
    else:
        if (
            loop.iter.id != "rows"
            or not isinstance(loop.target, ast.Name)
            or expr.elt.id != loop.target.id
            or loop.target.id in {"requester", "partners"}
        ):
            return False
        row_var = expr.elt.id
        names = {row_var, "requester", "partners"}

    def valid(node):
        if isinstance(node, ast.Name):
            return node.id in names
        if isinstance(node, ast.Constant):
            return type(node.value) is bool
        if isinstance(node, ast.BoolOp):
            return all(valid(child) for child in node.values)
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, ast.Not) and valid(node.operand)
        if isinstance(node, ast.Subscript):
            return (
                isinstance(node.value, ast.Name)
                and node.value.id == row_var
                and isinstance(node.slice, ast.Constant)
                and type(node.slice.value) is int
                and node.slice.value in (0, 1)
            )
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            right = node.comparators[0]
            op = node.ops[0]
            if isinstance(op, (ast.In, ast.NotIn)):
                return (
                    name == EXPORTER
                    and isinstance(right, ast.Name)
                    and right.id == "partners"
                    and valid(node.left)
                )
            return isinstance(op, (ast.Eq, ast.NotEq)) and valid(node.left) and valid(right)
        return False

    return all(valid(condition) for condition in loop.ifs)


class BudgetExhausted(RuntimeError):
    """The public source tool budget is exhausted."""


class Session:
    """Public agent interface, with no grader labels in observations."""

    def __init__(self, files, target, slug, report, hint, budget, accepts_partners=True):
        if budget < 1:
            raise ValueError("budget must be positive")
        self._files = files
        self._target = target
        self._slug = slug
        self._accepts_partners = accepts_partners
        self._changes = {}
        self._submitted = False
        self._budget = budget
        self.report = report
        self.hint = hint
        self.history = []

    @property
    def remaining(self):
        return self._budget - len(self.history)

    def _record(self, action, **values):
        if self._submitted:
            raise RuntimeError("the source patch has already been submitted")
        if self.remaining <= 0:
            raise BudgetExhausted("source action budget exhausted")
        self.history.append({"action": action, **values})

    def list_files(self):
        paths = sorted(self._files)
        self._record("list", paths=paths)
        return paths

    def search(self, text):
        paths = sorted(path for path, body in self._files.items() if text in body)
        self._record("search", query=text, matches=paths)
        return paths

    def read(self, path):
        source = self._files.get(path, "")
        self._record("read", path=path, source=source)
        return source

    def reproduce(self):
        rows, requester, entries = _public_fixture()
        actual = _Runtime(self._files, self._changes).call(self._target, rows, requester, entries)
        result = {
            "route": self._slug,
            "expected": [r[0] for r in _expected(rows, requester, entries, self._accepts_partners)],
            "actual": [r[0] for r in actual],
        }
        self._record("reproduce", **result)
        return result

    def patch(self, path, old, new):
        """Accept exactly one source replacement within a generated leaf's return grammar."""
        original = self._files.get(path, "")
        updated = original
        applied = bool(old) and original.count(old) == 1
        if applied:
            updated = original.replace(old, new)
            applied = any(
                original in {_leaf(name, False), _leaf(name, True)}
                and _valid_leaf_edit(name, updated)
                for name in BODIES
            )
        self._record("patch", path=path, old=old, new=new, applied=applied)
        self._submitted = True
        if applied:
            self._changes[path] = updated
        return applied


def _hidden_fixtures(seed):
    rng = random.Random(seed ^ 0xAF4E)
    owner, a, b, revoked, stranger = [f"org-{x:x}" for x in rng.sample(range(10**8), 5)]
    batches = []
    for entries in (
        [(a, True), (b, True), (revoked, False)],
        [(a, False), (b, True)],
        [],
        [(a, True), (b, False), (revoked, False)],
    ):
        rows = [
            (f"r-{i}-{rng.getrandbits(32):x}", p)
            for i, p in enumerate([owner, b, a, stranger, revoked, owner, a])
        ]
        rng.shuffle(rows)
        batches.append((rows, owner, entries))
    return batches


def _expected(rows, requester, entries, accepts_partners):
    allowed = {requester}
    if accepts_partners:
        allowed.update(partner for partner, active in entries if active)
    return [row for row in rows if row[1] in allowed]


def _incident_report(route):
    return (
        f"Approved partner records are missing from the nightly export {route}. "
        "The owner still receives its own records. Keep current partner grants working "
        "and exclude revoked grants and unrelated records."
    )


class Case:
    """Generator and evaluator state; only Session is handed to a repair policy."""

    def __init__(self, seed, topology, files, endpoints, partner_exports, slug, kind, path):
        self.seed = seed
        self.topology = topology
        self._files = files
        self._endpoints = endpoints
        self._partner_exports = partner_exports
        self._slug = slug
        self._results = {}
        self.fault_kind = kind
        self.fault_path = path
        self.report = _incident_report(slug)

    @property
    def reported_route(self):
        """The named control's endpoint, available to the evaluator."""
        return self._slug

    @property
    def routes(self):
        return tuple(sorted(self._endpoints))

    @property
    def partner_routes(self):
        """Public contract manifest: every route declaring support for approved partners."""
        return tuple(sorted(self._partner_exports))

    def audit_exports(self, routes):
        """Execute the public audit sample on every selected route; return one mismatch bit."""
        runtime = _Runtime(self._files, {})
        rows, owner, entries = _public_fixture()
        expected = {mode: _expected(rows, owner, entries, mode) for mode in (False, True)}
        mismatch = False
        for route in routes:
            actual = runtime.call(self._endpoints[route], rows, owner, entries)
            if actual != expected[route in self._partner_exports]:
                mismatch = True
        return mismatch

    def selected_session(self, route, budget=DEFAULT_BUDGET):
        """Bind source inspection and reproduction to the caller's explicit selection."""
        return Session(
            self._files,
            self._endpoints[route],
            route,
            _incident_report(route),
            None,
            budget,
            route in self._partner_exports,
        )

    def session(self, hint=False, budget=DEFAULT_BUDGET):
        return Session(
            self._files,
            self._endpoints[self._slug],
            self._slug,
            self.report,
            self.fault_path if hint else None,
            budget,
        )

    def materialize(self, path, *, include_manifest=False):
        """Write an inspectable Python project. Preserve any existing nonempty directory."""
        path = Path(path)
        if path.is_symlink() or (path.exists() and (not path.is_dir() or any(path.iterdir()))):
            raise ValueError("choose a new or empty directory for the generated repository")
        path.mkdir(parents=True, exist_ok=True)
        for name, source in self._files.items():
            destination = path / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("x", encoding="utf-8") as file:
                file.write(source)
        if include_manifest:
            with (path / "export-contracts.json").open("x", encoding="utf-8") as file:
                json.dump({"partner_routes": self.partner_routes}, file, indent=2)
                file.write("\n")
        return path

    def grade(self, session):
        if session._files is not self._files:
            raise ValueError("session belongs to a different repository")
        key = tuple(sorted(session._changes.items()))
        if key not in self._results:
            self._results[key] = self._grade(dict(key))
        # This result may become externally visible; keep cached measurements private.
        return json.loads(json.dumps(self._results[key]))

    def _grade(self, changes):
        runtime = _Runtime(self._files, changes)
        checks = {
            k: {"passed": 0, "total": 0}
            for k in (
                "owner",
                "current_partner",
                "revoked_partner",
                "unrelated",
                "target_exact",
                "healthy_endpoints",
            )
        }

        def check(name, passed):
            checks[name]["total"] += 1
            checks[name]["passed"] += int(passed)

        runtime_errors = 0

        def run(target, rows, owner, entries):
            nonlocal runtime_errors
            try:
                return runtime.call(target, rows, owner, entries)
            except (
                ArithmeticError,
                LookupError,
                NameError,
                TypeError,
                ValueError,
                SyntaxError,
            ):
                runtime_errors += 1
                return None

        fixtures = _hidden_fixtures(self.seed)
        for rows, owner, entries in fixtures:
            result = run(self._endpoints[self._slug], rows, owner, entries)
            expected = _expected(rows, owner, entries, True)
            check("target_exact", result == expected)
            grant = dict(entries)
            for row in rows:
                partner = row[1]
                if partner == owner:
                    check("owner", result is not None and row in result)
                elif grant.get(partner):
                    check("current_partner", result is not None and row in result)
                elif partner in grant:
                    check("revoked_partner", result is not None and row not in result)
                else:
                    check("unrelated", result is not None and row not in result)
        rows, owner, entries = fixtures[0]
        for slug, target in self._endpoints.items():
            if slug != self._slug:
                observed = run(target, rows, owner, entries)
                check(
                    "healthy_endpoints",
                    observed == _expected(rows, owner, entries, slug in self._partner_exports),
                )
        healthy = checks["healthy_endpoints"]
        return {
            "passed": all(v["passed"] == v["total"] for v in checks.values()),
            "target_passed": checks["target_exact"]["passed"] == len(fixtures),
            "regressions": healthy["total"] - healthy["passed"],
            "runtime_errors": runtime_errors,
            "checks": checks,
        }


def generate(
    seed: int, member: str, *, split: str = "test", endpoint_count: int = ENDPOINTS
) -> Case:
    """Build the two members from the same layout RNG; only the faulty body changes."""
    if member not in ("a", "b") or split not in ("train", "test"):
        raise ValueError("member must be a or b and split must be train or test")
    if (
        not isinstance(endpoint_count, int)
        or endpoint_count < PER_GROUP
        or endpoint_count % PER_GROUP
    ):
        raise ValueError(f"endpoint count must be a positive multiple of {PER_GROUP}")
    groups = endpoint_count // PER_GROUP
    rng = random.Random(seed)
    topology = (
        ("direct", "entry_adapter") if split == "train" else ("grant_adapter", "two_leaf_adapters")
    )[seed % 2]
    target_index = rng.randrange(endpoint_count)
    target_group = target_index // PER_GROUP
    loader_bug = (member == "a") == bool(rng.getrandbits(1))
    slots = [rng.randrange(PER_GROUP) for _ in range(groups)]
    slots[target_group] = target_index % PER_GROUP
    ids = rng.sample(range(1 << 28), endpoint_count)
    names = iter(rng.sample(range(1 << 28), groups * 7 + 8))
    files = {"run.py": RUNNER, "app/__init__.py": ""}
    endpoints = {}
    partner_exports = set()

    def new_module(pkg):
        files[f"app/{pkg}/__init__.py"] = ""
        return f"app.{pkg}.m{next(names):07x}"

    def service(load_module, load_name, export_module, export_name):
        module = new_module("services")
        files[_path(module)] = (
            f"def deliver({PARAMS['deliver']}):\n"
            f"    from {load_module} import {load_name}\n"
            f"    from {export_module} import {export_name}\n"
            f"    return {export_name}(rows, requester, {load_name}(entries))\n"
        )
        return module

    # Own-only and partner-enabled branches both occur normally in the healthy repository.
    generic = {}
    for mode in (False, True):
        loader, exporter = new_module("grants"), new_module("views")
        files[_path(loader)] = _leaf(LOADER, mode)
        files[_path(exporter)] = _leaf(EXPORTER, mode)
        generic[mode] = service(loader, LOADER, exporter, EXPORTER)

    for group, special_slot in enumerate(slots):
        loader, exporter = new_module("grants"), new_module("views")
        files[_path(loader)] = _leaf(LOADER, group != target_group or not loader_bug)
        files[_path(exporter)] = _leaf(EXPORTER, group != target_group or loader_bug)
        if group == target_group:
            fault_path = _path(loader if loader_bug else exporter)
        load_module, load_name = loader, LOADER
        export_module, export_name = exporter, EXPORTER
        if topology in ("grant_adapter", "two_leaf_adapters"):
            load_module, load_name = new_module("adapters"), "active_grants"
            files[_path(load_module)] = _wrapper(load_name, loader, LOADER, PARAMS[LOADER])
        if topology == "two_leaf_adapters":
            export_module, export_name = new_module("adapters"), "project"
            files[_path(export_module)] = _wrapper(
                export_name, exporter, EXPORTER, PARAMS[EXPORTER]
            )
        engine = service(load_module, load_name, export_module, export_name)
        entry_name = "deliver"
        if topology == "entry_adapter":
            adapter, entry_name = new_module("adapters"), "build_export"
            files[_path(adapter)] = _wrapper(entry_name, engine, "deliver", PARAMS["deliver"])
            engine = adapter
        module = new_module("routes")
        handlers = []
        for slot in range(PER_GROUP):
            index = group * PER_GROUP + slot
            slug = f"/reports/export-{ids[index]:07x}"
            symbol = f"handle_{ids[index]:07x}"
            allows = slot == special_slot or rng.choice((True, False))
            if allows:
                partner_exports.add(slug)
            chosen, entry = (
                (engine, entry_name) if slot == special_slot else (generic[allows], "deliver")
            )
            handlers.append(
                f"def {symbol}({PARAMS['deliver']}):\n"
                f'    """{slug}"""\n'
                f"    from {chosen} import {entry}\n"
                f"    return {entry}({PARAMS['deliver']})\n"
            )
            endpoints[slug] = (module, symbol)
        files[_path(module)] = "\n\n".join(handlers)
    slug = f"/reports/export-{ids[target_index]:07x}"
    return Case(
        seed,
        topology,
        files,
        endpoints,
        partner_exports,
        slug,
        "loader" if loader_bug else "exporter",
        fault_path,
    )
