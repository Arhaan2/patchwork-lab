"""Fit source navigation and repair choices from grades on synthetic partner exports."""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import random
import re
from collections import deque
from functools import lru_cache
from pathlib import Path

from . import grant_repo

FORMAT = "patchwork-grant-source-policy-v1"
TRAIN = range(40000, 40064)
BUDGET = 24
PARENTS = {
    "frozen": "99061f35171249e502b6845bd194bf0f86bce00ca47b52069b245fe1e22e6cf5",
    "fresh": "4631110061ab72b9b0eb777d037e5cef3b3b17ec18ad835922f4d24a2a9727ce",
}
# Each decision is made on public code. The environment never supplies the correct layer.
LEAF_CHOICES = ("read_all_inputs", "omit_an_input")
BODY_CHOICES = ("fewer_inputs", "more_inputs")
STRATEGIES = tuple(f"{leaf}/{body}" for leaf in LEAF_CHOICES for body in BODY_CHOICES)


@lru_cache(maxsize=256)
def _functions(source):
    return [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)]


def _args(function):
    return tuple(arg.arg for arg in function.args.args)


def _body(function, source):
    returns = [node for node in function.body if isinstance(node, ast.Return)]
    if len(returns) != 1 or returns[0].lineno != returns[0].end_lineno:
        return None
    expr = returns[0]
    names = {node.id for node in ast.walk(expr) if isinstance(node, ast.Name)}
    used = len(names.intersection(_args(function)))
    return source.splitlines()[expr.lineno - 1], used


def _imports(function):
    called = {
        node.func.id
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    refs = []
    for node in function.body:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
            for alias in node.names:
                if (alias.asname or alias.name) in called:
                    refs.append((node.module.replace(".", "/") + ".py", alias.name))
    return refs


class _Investigation:
    """Use only the report, optional hint and budgeted public source operations."""

    def __init__(self, session, checkpoint, strategy):
        self.session = session
        self.prefer_match = checkpoint["reference_relation"] == "same_schema"
        self.leaf_choice, self.body_choice = strategy.split("/")
        self.steps = []
        self.sources = {}
        self.diff = ""
        self.destination = None

    def log(self, action, detail, **extra):
        self.steps.append({"action": action, "detail": detail, **extra})

    def search(self, query):
        paths = self.session.search(query)
        excerpt = "\n".join(paths[:4])
        if len(paths) > 4:
            excerpt += f"\n… and {len(paths) - 4} more."
        self.log("search", f"{query!r} matched {len(paths)} file(s).\n{excerpt}", matches=paths[:4])
        return paths

    def read(self, path, *, route=None):
        if path not in self.sources:
            source = self.sources[path] = self.session.read(path)
            excerpt = source.rstrip()
            if route:
                # A single route file contains many handlers. Show the one the report names.
                for fn in _functions(source):
                    if ast.get_docstring(fn) == route:
                        excerpt = "\n".join(source.splitlines()[fn.lineno - 1 : fn.end_lineno])
                        break
            self.log("read", f"{path}\n{excerpt}", path=path)
        return self.sources[path]

    def trace(self):
        if self.session.hint:
            frontier = deque([(self.session.hint, None)])
        else:
            match = re.search(r"/reports/[a-z0-9-]+", self.session.report)
            if not match:
                return None
            route = match.group()
            paths = self.search(route)
            frontier = deque()
            for path in paths:
                if self.session.remaining < 3:
                    break
                source = self.read(path, route=route)
                for fn in _functions(source):
                    label = ast.get_docstring(fn) or ""
                    if (route == label) == self.prefer_match:
                        self.log("route", f"{fn.name} serves {label}.", path=path)
                        frontier.extend(_imports(fn))
                        break
                if frontier:
                    break

        visited = set()
        first_leaf = None
        while frontier and self.session.remaining >= 3:
            path, symbol = frontier.popleft()
            if (path, symbol) in visited:
                continue
            visited.add((path, symbol))
            source = self.read(path)
            for fn in _functions(source):
                if symbol is not None and fn.name != symbol:
                    continue
                refs = _imports(fn)
                if refs:
                    self.log(
                        "follow",
                        f"{fn.name} calls " + ", ".join(n for _, n in refs),
                        path=path,
                    )
                    frontier.extend(refs)
                    continue
                body = _body(fn, source)
                if body is None:
                    continue
                old, used = body
                leaf = (path, fn, old, used)
                if first_leaf is None:
                    first_leaf = leaf
                self.log("inspect", old.strip(), path=path)
                if (used == len(_args(fn))) == (self.leaf_choice == "read_all_inputs"):
                    return leaf
        return first_leaf

    def write(self, leaf):
        path, fn, old, used = leaf
        candidates = {old: used}
        paths = self.search(f"def {fn.name}(")
        for other in paths:
            if self.session.remaining < 2:
                break
            if other == path:
                continue
            code = self.read(other)
            for sibling in _functions(code):
                if sibling.name != fn.name or (_args(sibling) == _args(fn)) != self.prefer_match:
                    continue
                body = _body(sibling, code)
                if body:
                    candidate, n_inputs = body
                    candidates[candidate] = n_inputs
                    self.log("reference", candidate.strip(), path=other)
            if len(set(candidates.values())) > 1:
                break
            # The ranking is final if no candidate can improve the current extreme.
            if self.body_choice == "more_inputs" and len(_args(fn)) in candidates.values():
                break
            if self.body_choice == "fewer_inputs" and 0 in candidates.values():
                break
        rank = max if self.body_choice == "more_inputs" else min
        new = rank(candidates, key=candidates.__getitem__)
        self.destination = path
        if self.session.remaining < 1:
            return
        source = self.sources[path]
        if self.session.patch(path, old, new):
            self.diff = "".join(
                difflib.unified_diff(
                    source.splitlines(keepends=True),
                    source.replace(old, new, 1).splitlines(keepends=True),
                    fromfile="a/" + path,
                    tofile="b/" + path,
                )
            )
            self.log(
                "patch",
                self.diff or "Submitted the existing return expression.",
                path=path,
            )
        else:
            self.log("patch", "Source replacement rejected.", path=path)

    def run(self):
        result = self.session.reproduce()
        self.log("reproduce", json.dumps(result, sort_keys=True))
        leaf = self.trace()
        if leaf is not None and self.session.remaining >= 2:
            self.write(leaf)


def _episode(checkpoint, seed, member, file_hint, split, strategy):
    case = grant_repo.generate(seed, member, split=split)
    session = case.session(hint=file_hint, budget=BUDGET)
    return run_session(checkpoint, case, session, member, strategy)


def run_session(checkpoint, case, session, member, strategy):
    """Run the source policy against the provided session, then grade the original incident."""
    investigation = _Investigation(session, checkpoint, strategy)
    investigation.run()
    # The evaluator, outside the policy, owns all private fixtures and diagnosis.
    grade = case.grade(session)
    return {
        "seed": case.seed,
        "member": member,
        "hint": session.hint,
        "report": session.report,
        "success": grade["passed"],
        "actions": BUDGET - session.remaining,
        "grade": grade,
        "patch": investigation.diff,
        "path": investigation.destination,
        "steps": investigation.steps,
        "strategy": strategy,
    }


def _mean(stat):
    return stat["reward_sum"] / stat["trials"] if stat["trials"] else 0.0


def train(agent, seeds, root):
    """Explore four joint source strategies, crediting only the native terminal result."""
    seeds = tuple(seeds)
    if not seeds or seeds != tuple(sorted(set(seeds))) or not set(seeds).issubset(TRAIN):
        raise ValueError("Use distinct ascending seeds from the source-policy training split.")
    raw = (Path(root) / "benchmarks/governing-checkpoints" / f"{agent}.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PARENTS[agent]:
        raise ValueError("Unexpected governing-contract parent checkpoint.")
    rows = json.loads(raw)["row"]
    relation = max(rows, key=lambda key: rows[key][1] / rows[key][0])
    stats = {key: {"trials": 0, "reward_sum": 0} for key in STRATEGIES}
    policy_seed = int(digest[:8], 16)
    rng = random.Random(policy_seed)
    checkpoint = {
        "format": FORMAT,
        "agent": agent,
        "parent_sha256": digest,
        "reference_relation": relation,
        "scores": stats,
    }
    wins = 0
    for seed in seeds:
        members = ["a", "b"]
        rng.shuffle(members)
        for member in members:
            least = min(row["trials"] for row in stats.values())
            strategy = rng.choice([key for key in STRATEGIES if stats[key]["trials"] == least])
            ep = _episode(checkpoint, seed, member, False, "train", strategy)
            wins += int(ep["success"])
            row = stats[strategy]
            row["trials"] += 1
            row["reward_sum"] += 1 if ep["success"] else -1
    checkpoint["strategy"] = max(
        (s for s in STRATEGIES if stats[s]["trials"]), key=lambda s: _mean(stats[s])
    )
    checkpoint["training"] = {
        "seed_range": [seeds[0], seeds[-1]],
        "layouts": len(seeds),
        "episodes": 2 * len(seeds),
        "passed": wins,
        "policy_seed": policy_seed,
        "hints": False,
        "seed_manifest_sha256": hashlib.sha256(json.dumps(list(seeds)).encode()).hexdigest(),
        "reward": "+1 complete behavioral repair; -1 otherwise",
    }
    return checkpoint


def frozen_strategy(checkpoint):
    if (
        checkpoint["format"] != FORMAT
        or checkpoint["parent_sha256"] != PARENTS.get(checkpoint["agent"])
        or checkpoint["strategy"] not in STRATEGIES
    ):
        raise ValueError("Use a released-lineage source checkpoint.")
    return checkpoint["strategy"]


def rollout(checkpoint, seed, member, file_hint=False, *, split="test"):
    return _episode(checkpoint, seed, member, file_hint, split, frozen_strategy(checkpoint))
