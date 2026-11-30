"""Locate and repair a reversed scale conversion in an integer telemetry exporter."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, replace
from functools import lru_cache

from .consumer_env import MEMBERS
from .environment import _fields
from .group_choice_env import GroupChoiceEnv, _cohorts_for_batch
from .localization_env import EXPORTS
from .registry_env import RegistryEnv
from .telemetry_stream.converters import OPERATORS, converter_source
from .telemetry_stream.exporter import UNIT_PAIRS, Stream, UnitContract
from .telemetry_stream.source_program import ConverterError

TELEMETRY_VERSION = "patchwork-telemetry-conversion-1"
LEVELS = ("capture", "device", "channel", "descriptor", "pipeline", "binding", "source", "consumer")
POINTERS = (
    "capture_id",
    "device_id",
    "channel_id",
    "descriptor_id",
    "pipeline_id",
    "binding_id",
    "module_id",
)


def _digest(seed, domain):
    return hashlib.sha256(f"{TELEMETRY_VERSION}/{seed}/{domain}".encode()).digest()


@dataclass(frozen=True)
class Batch:
    exports: tuple[Stream, ...]
    target: Stream
    request: int
    expected: int
    actual: int


@lru_cache(maxsize=8)
def _batch(seed):
    rng = random.Random(_digest(seed, "streams"))
    ids = rng.sample(range(2**32), EXPORTS)
    target_index = rng.randrange(EXPORTS)
    streams = []
    for i, code in enumerate(ids):
        to_fine = bool(rng.getrandbits(1))
        contract = UnitContract(*rng.choice(UNIT_PAIRS), to_fine)
        multiply = not to_fine if i == target_index else to_fine
        streams.append(Stream(f"stream-{code:08x}", contract, "multiply" if multiply else "divide"))
    target = streams[target_index]
    reading = rng.randint(2, 10) * target.contract.factor + rng.randint(1, 16)
    expected, actual = target.outputs(reading)
    return Batch(tuple(streams), target, reading, expected, actual)


@lru_cache(maxsize=8)
def _context(seed):
    return _cohorts_for_batch(seed, _batch(seed))


@lru_cache(maxsize=4)
def _layout(seed):
    return TelemetryLayout(seed)


class TelemetryLayout:
    """A telemetry capture indexes devices, channel descriptors and conversion bindings."""

    _load_batch = staticmethod(_batch)
    _hash = staticmethod(_digest)
    _boundary_reading = None

    def __init__(self, seed):
        self.seed = seed
        self.batch = self._load_batch(seed)
        self.paths = {}
        self.route_paths = [()]
        for _ in LEVELS:
            path = self.route_paths[-1]
            children, selected = self._children(path)
            self.route_paths.append(children[selected])
        self.route = [self._id(path) for path in self.route_paths[1:]]
        self.local_member = MEMBERS[self._hash(seed, "ownership")[0] % 2]
        self.report = self.read_path((), MEMBERS[0])

    def _children(self, path):
        # Generate records on demand. Even discarded branches can be inspected to the leaves.
        rng = random.Random(self._hash(self.seed, ("children", path)))
        children = [(*path, i) for i in range(rng.randint(2, 4))]
        return children, rng.randrange(len(children))

    def _id(self, path):
        if not path:
            return self.batch.target.component
        component = f"{LEVELS[len(path) - 1]}-{self._hash(self.seed, path)[:8].hex()}"
        self.paths[component] = path
        return component

    def _stream(self, path):
        if path == self.route_paths[len(path)]:
            return self.batch.target
        index = int.from_bytes(self._hash(self.seed, ("stream", path))[:4]) % EXPORTS
        return self.batch.exports[index]

    @staticmethod
    def _destinations(stream):
        name = stream.component.removeprefix("stream-")
        return {"shared": f"calibration/c_{name}.py", "local": f"overrides/s_{name}.py"}

    def _inheritor(self, stream, member):
        # The alternate member uses the inverse units at the other inherited call site.
        invert = member == self.local_member
        contract = replace(stream.contract, to_fine=stream.contract.to_fine != invert)
        return Stream("frame-index", contract, stream.shared)

    @staticmethod
    def _isolated(stream):
        override = "multiply" if stream.contract.to_fine else "divide"
        return Stream("isolated-display", stream.contract, stream.shared, override)

    def read(self, component, member):
        return self.read_path(self.paths[component], member)

    def read_path(self, path, member):
        depth = len(path)
        kind = LEVELS[depth - 1] if depth else "export"
        record = dict(
            kind=kind, component=self._id(path), links=[], selector_name=None, selector=None
        )
        stream = self._stream(path)
        reading = self.batch.request
        if kind == "consumer":
            parent = path[:-1]
            children, selected = self._children(parent)
            inherits = path == children[selected]
            parent_stream = self._stream(parent)
            other = (
                self._inheritor(parent_stream, member)
                if inherits
                else self._isolated(parent_stream)
            )
            record.update(
                consumer=other.component,
                effective_rule=self._id(parent) if inherits else f"isolated-{self._id(path)}",
                contract=other.contract.public(),
                reading=reading,
                expected=other.contract.expected(reading),
            )
            return record

        children, selected = self._children(path)
        links = [
            dict(
                key=f"ref-{self._hash(self.seed, ('pointer', p))[:6].hex()}", component=self._id(p)
            )
            for p in children
        ]
        record.update(links=links)
        if kind == "source":
            for i, link in enumerate(links):
                link["effective_rule"] = (
                    record["component"] if i == selected else f"isolated-{link['component']}"
                )
            record.update(
                module=self._destinations(stream)["shared"],
                operation=stream.shared,
                factor=stream.installed_factor,
                source=converter_source(stream.shared, stream.installed_factor),
                available_edits=list(OPERATORS),
                summary=(
                    "Read the converter and identify the frame consumer inheriting this module."
                ),
            )
        else:
            record.update(selector_name=POINTERS[depth], selector=links[selected]["key"])
            if kind == "export":
                record.update(
                    version=TELEMETRY_VERSION,
                    investigation_levels=len(LEVELS),
                    fixture={"reading": reading, **stream.contract.public()},
                    expected=self.batch.expected,
                    actual=self.batch.actual,
                    summary="The exported integer reading disagrees with its unit contract.",
                )
            elif kind == "binding":
                record.update(
                    candidates=self._destinations(stream),
                    summary=(
                        "The stream can inherit its shared module or install a local converter."
                    ),
                )
            elif kind == "descriptor":
                record.update(
                    contract=stream.contract.public(), rounding="floor to whole output units"
                )
            elif kind == "pipeline":
                record.update(stage="convert integer reading before writing frame")
            elif kind == "capture":
                record.update(sample_format="signed integer")
            elif kind == "device":
                record.update(device_protocol="measurement frame")
            elif kind == "channel":
                record.update(quantity=stream.contract.fine)
        return record

    def _grading_target(self, member):
        return self.batch.target

    def _grade_inputs(self, target):
        return (
            -target.contract.factor - 1,
            -1,
            0,
            1,
            target.contract.factor - 1,
            target.contract.factor,
            target.contract.factor + 1,
            self.batch.request,
        )

    def grade(self, member, component, edit, evidence, *, factor=None, program=None):
        target = self._grading_target(member)
        destinations = self._destinations(target)
        scope = next((k for k, v in destinations.items() if v == component), None)
        if component is not None and scope is None:
            raise ValueError("Choose a conversion module offered by the stream binding.")
        if program is not None:
            if edit != "source" or factor is not None:
                raise ValueError("A source edit must contain only the replacement program.")
        elif edit == "factor":
            if type(factor) is not int or factor < 1:
                raise ValueError("Supply a positive integer factor.")
        elif factor is not None:
            raise ValueError("Only a factor edit accepts a replacement scale.")
        elif edit is not None and edit not in OPERATORS:
            raise ValueError("A conversion edit must select multiply or divide.")
        direction = edit if edit in OPERATORS else target.shared
        inputs = self._grade_inputs(target)
        sibling = self._inheritor(target, member)
        isolated = self._isolated(target)
        failures = baseline_failures = sibling_regressions = siblings_passed = 0
        examples = []
        diagnostic = {}
        if program is not None:
            diagnostic.update(
                source_valid=program.error is None, source_error=program.error, execution_errors=0
            )
        for stream in (target, sibling, isolated):
            before_failed = after_failed = 0
            for reading in inputs:
                expected, before = stream.outputs(reading)
                try:
                    actual = stream.emit(
                        reading,
                        shared=direction if scope == "shared" else None,
                        shared_factor=factor if scope == "shared" else None,
                        override=direction if scope == "local" and stream is target else None,
                        override_factor=factor if scope == "local" and stream is target else None,
                        shared_converter=program if scope == "shared" else None,
                        override_converter=program
                        if scope == "local" and stream is target
                        else None,
                    )
                except ConverterError as exc:
                    actual = None
                    diagnostic["execution_errors"] += 1
                    if diagnostic["source_error"] is None:
                        diagnostic["source_error"] = str(exc)
                before_failed += before != expected
                after_failed += actual != expected
                if stream is target and reading == self._boundary_reading:
                    diagnostic["boundary"] = dict(reading=reading, expected=expected, actual=actual)
                if actual != expected and not any(
                    e["component"] == stream.component for e in examples
                ):
                    examples.append(
                        dict(
                            component=stream.component,
                            reading=reading,
                            expected=expected,
                            actual=actual,
                        )
                    )
            baseline_failures += before_failed
            failures += after_failed
            if program is not None and stream is target:
                diagnostic["target_failures"] = after_failed
            if stream is not target:
                sibling_regressions += before_failed == 0 and after_failed > 0
                siblings_passed += after_failed == 0
        complete = [e for e in evidence if e in self.route] == self.route
        before_source = converter_source(target.shared, target.installed_factor)
        return dict(
            **diagnostic,
            passed=failures == 0 and complete,
            checks=len(inputs) * 3,
            failures=failures,
            baseline_failures=baseline_failures,
            siblings=2,
            siblings_passed=siblings_passed,
            sibling_regressions=sibling_regressions,
            scope=scope,
            edit=edit,
            scope_correct=scope == ("local" if member == self.local_member else "shared"),
            edit_correct=edit == ("multiply" if target.contract.to_fine else "divide"),
            evidence=list(evidence),
            evidence_complete=complete,
            active_route=self.route,
            source_before=before_source,
            source_after=program.source
            if program is not None
            else converter_source(direction, target.installed_factor if factor is None else factor),
            examples=examples,
            summary=f"{failures} behavioral checks failed across the export and its two consumers.",
        )


class TelemetryRepairEnv(RegistryEnv):
    """Inspect discovered telemetry records and submit a direction edit to one binding."""

    _load_layout = staticmethod(_layout)

    def _grade(self, component, edit, evidence):
        return self._layout.grade(self._member, component, edit, evidence)

    def step(self, action):
        if not isinstance(action, dict) or action.get("type") != "abstain":
            return super().step(action)
        if self._layout is None or self._ended:
            raise RuntimeError("Call reset before taking another step.")
        self._steps += 1
        self._ended = True
        try:
            _fields(action, {"type", "evidence"})
            evidence = action["evidence"]
            if not isinstance(evidence, list) or not all(
                isinstance(key, str) and key in self._inspected for key in evidence
            ):
                raise ValueError("Cite only records inspected in this episode.")
            grade = self._grade(None, None, evidence)
            return self._observation("grade", grade), -1.0, True, False, self._info()
        except ValueError as exc:
            return (
                self._observation("error", {"message": str(exc)}),
                -1.0,
                True,
                False,
                self._info(),
            )


class TelemetryEnv(GroupChoiceEnv):
    """Run the original one-clue group checks on executed telemetry fixtures."""

    _repair_type = TelemetryRepairEnv
    _load_batch = staticmethod(_batch)
    _load_context = staticmethod(_context)
    _request_field = "reading"


def reference_repair(env, initial):
    """Positive control using only the observed pointers, numeric outputs and contracts."""
    from .localization_study import transition

    report = record = initial["data"]
    trace, route = [], []
    while record["links"]:
        if "candidates" in record:
            binding = record["candidates"]
        if record["kind"] == "source":
            factor = record["factor"]
            child = next(x for x in record["links"] if x["effective_rule"] == record["component"])
        else:
            child = next(x for x in record["links"] if x["key"] == record["selector"])
        route.append(child["component"])
        event = transition(env, {"type": "inspect", "component": child["component"]})
        trace.append(event)
        record = event["observation"]["data"]
    reading = report["fixture"]["reading"]
    edit = next(
        op
        for op, value in (("multiply", reading * factor), ("divide", reading // factor))
        if value == report["expected"]
    )
    scope = "shared" if record["expected"] == report["expected"] else "local"
    submitted = transition(
        env, dict(type="submit", component=binding[scope], edit=edit, evidence=route)
    )
    trace.append(submitted)
    grade = submitted["observation"]["data"]
    return dict(
        scope=scope, edit=edit, route=route, grade=grade, success=grade["passed"], trace=trace
    )
