"""Bounded interpreter for Boolean predicates over synthetic export rows."""

import ast
from collections.abc import Callable
from dataclasses import dataclass

_SIGNATURE = ast.dump(ast.parse("def include(owner, requester, grants): pass").body[0].args)
_PARTIES = {"owner": 0, "requester": 1}


def _predicate(node):
    """Build a predicate using only reviewed Boolean and comparison operations."""
    match node:
        case ast.Constant(value=value) if type(value) is bool:
            return lambda args: value
        case ast.UnaryOp(op=ast.Not(), operand=child):
            pred = _predicate(child)
            return lambda args: not pred(args)
        case ast.BoolOp(op=ast.Or() | ast.And() as op, values=values):
            reduce = any if isinstance(op, ast.Or) else all
            predicates = [_predicate(child) for child in values]
            return lambda args: reduce(pred(args) for pred in predicates)
        case ast.Compare(left=ast.Name(id=lhs), ops=[op], comparators=[ast.Name(id=rhs)]) if (
            lhs in _PARTIES
        ):
            index = _PARTIES[lhs]
            if rhs in _PARTIES and isinstance(op, (ast.Eq, ast.NotEq)):
                other = _PARTIES[rhs]
                positive = isinstance(op, ast.Eq)
                return lambda args: (args[index] == args[other]) == positive
            if rhs == "grants" and isinstance(op, (ast.In, ast.NotIn)):
                positive = isinstance(op, ast.In)
                return lambda args: (args[index] in args[2]) == positive
    raise ValueError("Use Boolean tenant comparisons, grant membership, and/or/not, True or False.")


@dataclass(frozen=True)
class FilterProgram:
    source: str
    predicate: Callable[[tuple], bool] | None
    error: str | None

    @classmethod
    def parse(cls, source):
        if not isinstance(source, str):
            raise ValueError("Supply a filter module as source text.")
        try:
            if len(source) > 2048:
                raise ValueError("Filter source exceeds 2,048 characters.")
            tree = ast.parse(source)
            if sum(1 for _ in ast.walk(tree)) > 96:
                raise ValueError("Filter source exceeds 96 syntax nodes.")
            match tree.body:
                case [ast.FunctionDef(name="include", body=[ast.Return(value=expr)]) as fn] if (
                    ast.dump(fn.args) == _SIGNATURE
                    and not fn.decorator_list
                    and not fn.returns
                    and not fn.type_params
                ):
                    return cls(source, _predicate(expr), None)
            raise ValueError("Define include(owner, requester, grants) with one Boolean return.")
        except (SyntaxError, UnicodeError, RecursionError):
            error = "Invalid Python filter syntax."
        except ValueError as exc:
            error = str(exc)
        return cls(source, None, error)

    def select(self, fixture, requester, grants):
        if self.predicate is None:
            raise ValueError(self.error)
        return [
            record
            for record, owner in fixture.records
            if self.predicate((owner, requester, grants))
        ]
