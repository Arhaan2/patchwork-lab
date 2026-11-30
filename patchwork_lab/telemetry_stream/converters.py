"""Source for generated fixed-scale telemetry converters."""

from functools import lru_cache

OPERATORS = {"multiply": "*", "divide": "//"}


def converter_source(direction: str, factor: int) -> str:
    """Return the exact Python module installed at a conversion binding."""
    if direction not in OPERATORS or type(factor) is not int or factor < 1:
        raise ValueError("A converter needs multiply or divide and a positive integer scale.")
    return (
        f"SCALE = {factor}\n\n"
        f"def convert(reading):\n    return reading {OPERATORS[direction]} SCALE\n"
    )


@lru_cache(maxsize=32)
def converter(direction: str, factor: int):
    # Only our two direction tokens and a validated integer can enter generated source.
    source = converter_source(direction, factor)
    namespace = {"__builtins__": {}}
    exec(compile(source, "<telemetry converter>", "exec"), namespace)
    return namespace["convert"]
