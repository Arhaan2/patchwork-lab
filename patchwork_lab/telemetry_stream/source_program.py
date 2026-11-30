"""Interpret the bounded integer arithmetic used by submitted telemetry converters."""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable
from dataclasses import dataclass

_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_ARGUMENTS = ast.dump(ast.parse("def convert(reading): pass").body[0].args)


class ConverterError(ValueError):
    """The submitted module could not produce a bounded integer."""


def _integer(value):
    if type(value) is not int or value.bit_length() > 63:
        raise ConverterError("Integer literals, readings and results must fit in 63 bits.")
    return value


def _expression(node, names):
    """Build arithmetic functions exclusively from supported expression nodes."""
    if isinstance(node, ast.Constant):
        literal = _integer(node.value)
        return lambda reading: literal
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        unary = _UNARY[type(node.op)]
        operand = _expression(node.operand, names)
        return lambda reading: _integer(unary(operand(reading)))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        binary = _BINARY[type(node.op)]
        left, right = _expression(node.left, names), _expression(node.right, names)
        return lambda reading: _integer(binary(left(reading), right(reading)))
    raise ConverterError("Use integer constants, reading, declared names and +, -, *, or //.")


def _converter(source):
    if len(source) > 2048:
        raise ConverterError("Converter source exceeds 2,048 characters.")
    module = ast.parse(source)
    if sum(1 for _ in ast.walk(module)) > 96:
        raise ConverterError("Converter exceeds the 96-node expression budget.")
    if not module.body or not isinstance(module.body[-1], ast.FunctionDef):
        raise ConverterError("Supply a module ending in def convert(reading).")
    fn = module.body[-1]
    if (
        fn.name != "convert"
        or ast.dump(fn.args) != _ARGUMENTS
        or fn.decorator_list
        or fn.returns
        or fn.type_params
        or len(fn.body) != 1
        or not isinstance(fn.body[0], ast.Return)
    ):
        raise ConverterError("Use def convert(reading) with a single return expression.")
    names = {}
    for declaration in module.body[:-1]:
        match declaration:
            case ast.Assign(targets=[ast.Name(id=name)], value=expression) if name not in {
                "convert",
                "reading",
                *names,
            }:
                value = _expression(expression, names)(0)
                names[name] = lambda reading, value=value: value
            case _:
                raise ConverterError("Only uniquely named integer constants may precede convert.")
    names["reading"] = _integer
    return _expression(fn.body[0].value, names)


@dataclass(frozen=True)
class SourceProgram:
    source: str
    convert: Callable[[int], int] | None
    error: str | None

    @classmethod
    def parse(cls, source):
        if not isinstance(source, str):
            raise ConverterError("Supply the converter module as source text.")
        try:
            return cls(source, _converter(source), None)
        except (SyntaxError, RecursionError, UnicodeError):
            error = "Invalid Python converter syntax."
        except ZeroDivisionError:
            error = "Integer division by zero in a module constant."
        except ConverterError as exc:
            error = str(exc)
        return cls(source, None, error)

    def __call__(self, reading):
        if self.convert is None:
            raise ConverterError(self.error)
        try:
            return self.convert(_integer(reading))
        except ZeroDivisionError:
            raise ConverterError("Integer division by zero.") from None
