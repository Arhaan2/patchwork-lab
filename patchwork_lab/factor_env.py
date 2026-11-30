"""Mixed telemetry repairs with independent installed scales and target unit contracts."""

from __future__ import annotations

import hashlib
import random
from functools import lru_cache

from .consumer_env import BUDGET
from .group_choice_env import _cohorts_for_batch
from .localization_env import EXPORTS, GROUP_BUDGET
from .localization_study import transition
from .telemetry_env import Batch, TelemetryEnv, TelemetryLayout, TelemetryRepairEnv
from .telemetry_stream.converters import converter
from .telemetry_stream.exporter import UNIT_PAIRS, Stream, UnitContract

FACTOR_VERSION = "patchwork-telemetry-factor-1"
UNITS = (*UNIT_PAIRS, ("microsecond", "second", 1_000_000))
SCALES = tuple(sorted({factor for _, _, factor in UNITS}))


def _digest(seed, domain):
    return hashlib.sha256(f"{FACTOR_VERSION}/{seed}/{domain}".encode()).digest()


def _unit(rng, factor, direction):
    units = rng.choice([pair for pair in UNITS if pair[2] == factor])
    return UnitContract(*units, to_fine=direction == "multiply")


def _fixture(seed):
    # Each shuffled block crosses the installed operation with both defect families.
    # Its two wrong-divisor witnesses agree for 1,000 and 1,024, even with the
    # installed module and expected result available. Boundary checks distinguish them.
    block, slot = divmod(seed, 8)
    rng = random.Random(_digest(block, "matched fixtures"))
    roles = list(range(8))
    rng.shuffle(roles)
    role = roles[slot]
    installed = "divide" if role < 4 else "multiply"
    if installed == "divide":
        scale = rng.choice((60, 100)) if block % 2 == 0 else 1_000_000
        reading = rng.randrange(2048, 2800)
        other_scale = 1000 if role < 2 else 1024
    else:
        scale = rng.choice(SCALES)
        reading = rng.randrange(2050, 2900)
        alternatives = [f for f in SCALES if f != scale]
        other_scale = alternatives[0 if role < 6 else -1]
    if role % 2 == 0:
        contract = _unit(rng, other_scale, installed)
    else:
        opposite = "multiply" if installed == "divide" else "divide"
        contract = _unit(rng, scale, opposite)
    return installed, scale, contract, reading


@lru_cache(maxsize=8)
def _batch(seed):
    op, factor, contract, reading = _fixture(seed)
    rng = random.Random(_digest(seed, "streams"))
    ids = rng.sample(range(2**32), EXPORTS)
    target_index = rng.randrange(EXPORTS)
    streams = []
    for index, code in enumerate(ids):
        component = f"stream-{code:08x}"
        if index == target_index:
            stream = Stream(component, contract, op, shared_factor=factor)
        else:
            to_fine = bool(rng.getrandbits(1))
            units = UnitContract(*rng.choice(UNITS), to_fine)
            stream = Stream(component, units, "multiply" if to_fine else "divide")
        streams.append(stream)
    target = streams[target_index]
    expected, actual = target.outputs(reading)
    if expected == actual:
        raise ValueError("The mixed fixture must exhibit a real conversion failure.")
    return Batch(tuple(streams), target, reading, expected, actual)


@lru_cache(maxsize=8)
def _context(seed):
    return _cohorts_for_batch(seed, _batch(seed))


class FactorLayout(TelemetryLayout):
    _load_batch = staticmethod(_batch)
    _hash = staticmethod(_digest)

    def _inheritor(self, stream, member):
        contract = stream.contract
        if member == self.local_member:
            rng = random.Random(_digest(self.seed, ("inheriting consumer", stream.component)))
            contract = _unit(rng, stream.installed_factor, stream.shared)
        return Stream("frame-index", contract, stream.shared, shared_factor=stream.installed_factor)

    def read_path(self, path, member):
        data = super().read_path(path, member)
        kind = data["kind"]
        if kind == "export":
            data["version"] = FACTOR_VERSION
            # Only the descriptor declares the target's conversion ratio.
            del data["fixture"]["fine_per_coarse"]
        elif kind == "descriptor":
            contract = self._stream(path).contract
            data["contract"].update(fine_unit=contract.fine, coarse_unit=contract.coarse)
        elif kind == "source":
            data["factor_edit"] = "factor"
        return data

    def grade(self, member, component, edit, evidence, *, factor=None, program=None):
        grade = super().grade(member, component, edit, evidence, factor=factor, program=program)
        target = self._grading_target(member)
        required = "multiply" if target.contract.to_fine else "divide"
        defect = "factor" if target.shared == required else "direction"
        candidates = [
            f
            for f in SCALES
            if converter(target.shared, f)(self.batch.request) == self.batch.expected
        ]
        grade.update(
            defect=defect,
            factor=factor,
            expected_factor=target.contract.factor,
            installed_factor=target.installed_factor,
            required_operation=required,
            installed_operation=target.shared,
            edit_correct=(edit == "factor" and factor == target.contract.factor)
            if defect == "factor"
            else edit == required,
            witness_factors=candidates,
            ambiguous_witness=len(candidates) > 1,
        )
        if program is not None:
            grade["edit_correct"] = grade["target_failures"] == 0
        return grade


@lru_cache(maxsize=4)
def _layout(seed):
    return FactorLayout(seed)


class FactorRepairEnv(TelemetryRepairEnv):
    _load_layout = staticmethod(_layout)
    mask_contract = False

    def _observation(self, event, data):
        observation = super()._observation(event, data)
        if self.mask_contract and event in ("report", "inspection"):
            record = observation["data"]
            if "fixture" in record:
                record["fixture"] = {"reading": record["fixture"]["reading"]}
            if "quantity" in record:
                record["quantity"] = None
            if "contract" in record:
                record["contract"] = None
        return observation

    def _submit(self, action, **parameters):
        if action.get("edit") == "factor":
            parameters["factor"] = action.get("factor")
        return super()._submit(action, **parameters)

    def _grade(self, component, edit, evidence, *, factor=None):
        return self._layout.grade(self._member, component, edit, evidence, factor=factor)


class FactorEnv(TelemetryEnv):
    """Same locator and investigation actions, with an additional numeric factor edit."""

    _repair_type = FactorRepairEnv
    _load_batch = staticmethod(_batch)
    _load_context = staticmethod(_context)

    def __init__(self, *, mask_contract=False, budget=BUDGET, group_budget=GROUP_BUDGET):
        super().__init__(budget=budget, group_budget=group_budget)
        self._repair.mask_contract = mask_contract


def reference_repair(env, initial):
    """Follow the public unit descriptor, binding and inheriting consumer to a repair."""
    report = record = initial["data"]
    trace, route = [], []
    while record["links"]:
        if record["kind"] == "descriptor":
            contract = record["contract"]
        if "candidates" in record:
            binding = record["candidates"]
        if record["kind"] == "source":
            source = record
            ref = next(x for x in record["links"] if x["effective_rule"] == record["component"])
        else:
            ref = next(x for x in record["links"] if x["key"] == record["selector"])
        route.append(ref["component"])
        step = transition(env, {"type": "inspect", "component": ref["component"]})
        trace.append(step)
        record = step["observation"]["data"]
    if contract is None:
        raise ValueError("The unit-aware reference requires the visible descriptor contract.")
    required = "divide" if contract["input_unit"] == contract["fine_unit"] else "multiply"
    scope = "shared" if report["expected"] == record["expected"] else "local"
    edit = "factor" if source["operation"] == required else required
    action = dict(type="submit", component=binding[scope], evidence=route, edit=edit)
    if edit == "factor":
        action["factor"] = contract["fine_per_coarse"]
    step = transition(env, action)
    trace.append(step)
    grade = step["observation"]["data"]
    return dict(
        scope=scope,
        edit=edit,
        factor=action.get("factor"),
        route=route,
        trace=trace,
        grade=grade,
        success=grade["passed"],
    )
