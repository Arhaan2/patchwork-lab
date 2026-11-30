"""Dispatch integer sensor readings through shared converters and per-stream overrides."""

from dataclasses import dataclass

from .converters import converter

# Each tuple names a fine unit, a coarse unit, and fine units per coarse unit.
UNIT_PAIRS = (
    ("millivolt", "volt", 1000),
    ("millisecond", "second", 1000),
    ("gram", "kilogram", 1000),
    ("byte", "kibibyte", 1024),
    ("minute", "hour", 60),
    ("centimeter", "meter", 100),
)


@dataclass(frozen=True, slots=True)
class UnitContract:
    fine: str
    coarse: str
    factor: int
    to_fine: bool

    def expected(self, reading: int) -> int:
        """Compute the reference result from units, rounding down to a whole output unit."""
        input_size, output_size = (self.factor, 1) if self.to_fine else (1, self.factor)
        return (reading * input_size) // output_size

    def public(self) -> dict:
        source, target = (self.coarse, self.fine) if self.to_fine else (self.fine, self.coarse)
        return dict(input_unit=source, output_unit=target, fine_per_coarse=self.factor)


@dataclass(frozen=True, slots=True)
class Stream:
    component: str
    contract: UnitContract
    shared: str
    override: str | None = None
    shared_factor: int | None = None
    override_factor: int | None = None

    @property
    def installed_factor(self):
        return self.contract.factor if self.shared_factor is None else self.shared_factor

    def emit(
        self,
        reading: int,
        *,
        shared=None,
        override=None,
        shared_factor=None,
        override_factor=None,
        shared_converter=None,
        override_converter=None,
    ) -> int:
        if override_converter is not None:
            return override_converter(reading)
        if shared_converter is not None and self.override is None and override is None:
            return shared_converter(reading)
        direction = override or self.override or shared or self.shared
        if override is not None or self.override is not None:
            factor = self.override_factor if override_factor is None else override_factor
        else:
            factor = shared_factor
        return converter(direction, self.installed_factor if factor is None else factor)(reading)

    def outputs(self, reading: int) -> tuple[int, int]:
        return self.contract.expected(reading), self.emit(reading)

    def fails(self, reading: int) -> bool:
        expected, observed = self.outputs(reading)
        return observed != expected
