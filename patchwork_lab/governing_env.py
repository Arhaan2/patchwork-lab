"""Choose the governing byte conversion contract through a consumer's schema reference."""

from __future__ import annotations

import hashlib
import random
from dataclasses import replace
from functools import lru_cache

from .consumer_env import MEMBERS
from .factor_env import FactorLayout, FactorRepairEnv
from .group_choice_env import _cohorts_for_batch
from .localization_study import transition
from .telemetry_env import Batch, TelemetryEnv
from .telemetry_env import _batch as telemetry_batch
from .telemetry_stream.exporter import Stream, UnitContract

GOVERNING_VERSION = "patchwork-governing-contract-1"
FACTORS = (1000, 1024)


def _digest(seed, domain):
    return hashlib.sha256(f"{GOVERNING_VERSION}/{seed}/{domain}".encode()).digest()


def _contract(factor):
    return UnitContract("byte", "block", factor, to_fine=False)


@lru_cache(maxsize=8)
def _batch(seed):
    original = telemetry_batch(seed)
    rng = random.Random(_digest(seed, "installed converter"))
    # All readings in this interval round to two under either legitimate contract.
    reading = rng.randrange(2048, 3000)
    target = Stream(
        original.target.component,
        _contract(rng.choice(FACTORS)),
        "divide",
        shared_factor=rng.choice((60, 100)),
    )
    exports = tuple(target if e is original.target else e for e in original.exports)
    expected, actual = target.outputs(reading)
    return Batch(exports, target, reading, expected, actual)


@lru_cache(maxsize=8)
def _context(seed):
    return _cohorts_for_batch(seed, _batch(seed))


class GoverningLayout(FactorLayout):
    _load_batch = staticmethod(_batch)
    _hash = staticmethod(_digest)
    _boundary_reading = 1023

    def __init__(self, seed):
        self.contract_records = {}
        self.consumer_options = {}
        # Each consecutive block of two seeds contains one local and one shared repair.
        block, slot = divmod(seed, 2)
        self.scope = "local" if slot == _digest(block, "scope")[0] % 2 else "shared"
        super().__init__(seed)

    def _options(self, consumer):
        if consumer not in self.consumer_options:
            ratios = list(FACTORS)
            random.Random(_digest(self.seed, ("ratios", consumer))).shuffle(ratios)
            options = []
            for slot, ratio in enumerate(ratios):
                schema = "schema-" + _digest(self.seed, ("schema", consumer, slot))[:8].hex()
                key = "contract-" + _digest(self.seed, ("contract", consumer, slot))[:8].hex()
                contract = _contract(ratio)
                self.contract_records[key] = dict(
                    kind="unit_contract",
                    component=key,
                    schema=schema,
                    contract=dict(
                        **contract.public(), fine_unit=contract.fine, coarse_unit=contract.coarse
                    ),
                    links=[],
                )
                options.append(dict(schema=schema, component=key))
            random.Random(_digest(self.seed, ("presentation", consumer))).shuffle(options)
            self.consumer_options[consumer] = options
        return self.consumer_options[consumer]

    def _active(self, consumer, member):
        options = self._options(consumer)
        index = _digest(self.seed, ("schema assignment", consumer))[0] % 2
        return options[index if member == MEMBERS[0] else 1 - index]

    def _grading_target(self, member):
        active = self._active(self.route[-1], member)
        factor = self.contract_records[active["component"]]["contract"]["fine_per_coarse"]
        return replace(self.batch.target, contract=_contract(factor))

    def _inheritor(self, stream, member):
        contract = stream.contract
        if self.scope == "local":
            contract = replace(
                contract, factor=stream.installed_factor, to_fine=stream.shared == "multiply"
            )
        return Stream("frame-index", contract, stream.shared, shared_factor=stream.installed_factor)

    def _isolated(self, stream):
        # The isolated display retains its own converter when the inheriting consumer rebinds.
        if stream.component == self.batch.target.component:
            stream = self.batch.target
        return super()._isolated(stream)

    def _grade_inputs(self, target):
        # Same inputs for both members, including values adjacent to each threshold.
        return (-1025, -1001, -1, 0, 1, 999, 1000, 1001, 1023, 1024, 1025, self.batch.request)

    def read(self, component, member):
        if component in self.contract_records:
            return self.contract_records[component]
        return super().read(component, member)

    def read_path(self, path, member):
        record = super().read_path(path, member)
        if record["kind"] == "export":
            record.update(version=GOVERNING_VERSION, investigation_levels=9)
        elif record["kind"] == "descriptor":
            record["contract_role"] = "default when the consumer has no schema binding"
        elif record["kind"] == "consumer":
            # The ordinary eight-record policy terminates here. Both schema references
            # are inspectable; their presentation order carries no authority.
            options = self._options(record["component"])
            active = self._active(
                record["component"], member if path == self.route_paths[-1] else MEMBERS[0]
            )
            record["contract"].pop("fine_per_coarse")
            record.update(
                active_schema=active["schema"],
                contract_options=options,
                summary=(
                    "The consumer's active wire schema selects the export contract. "
                    "Its frame index has a separate expected reading under the converter."
                ),
            )
        return record

    def grade(self, member, component, edit, evidence, *, factor=None, citation=None, program=None):
        grade = super().grade(member, component, edit, evidence, factor=factor, program=program)
        expected = self._active(self.route[-1], member)
        route = [*self.route, expected["component"]]
        complete = [key for key in evidence if key in route] == route
        cited = citation == expected["component"] and citation in evidence
        behavioral = grade["failures"] == 0
        grade.update(
            expected_schema=expected["schema"],
            expected_contract=expected["component"],
            cited_contract=citation,
            citation_correct=cited,
            checked_inputs=list(self._grade_inputs(self.batch.target)),
            scope_correct=grade["scope"] == self.scope,
            active_route=route,
            evidence_complete=complete,
            behavioral_passed=behavioral,
            passed=behavioral and complete and cited,
            summary=(
                f"{grade['failures']} behavioral checks failed. Governing contract "
                + ("cited." if cited else "citation missing or incorrect.")
            ),
        )
        return grade


@lru_cache(maxsize=4)
def _layout(seed):
    return GoverningLayout(seed)


@lru_cache(maxsize=8)
def _resolved_batch(seed, member):
    layout = _layout(seed)
    batch = layout.batch
    target = layout._grading_target(member)
    exports = tuple(target if export is batch.target else export for export in batch.exports)
    expected, actual = target.outputs(batch.request)
    return Batch(exports, target, batch.request, expected, actual)


class GoverningRepairEnv(FactorRepairEnv):
    _load_layout = staticmethod(_layout)

    def step(self, action):
        step = super().step(action)
        observation = step[0]
        if observation["event"] == "inspection":
            for option in observation["data"].get("contract_options", ()):
                self._visible.add(option["component"])
        return step

    def _submit(self, action, **parameters):
        # Legacy policies submit valid edits without a citation. Grade their actual
        # converter behavior even when the submission lacks the new evidence.
        if "citation" in action:
            citation = action["citation"]
            if not isinstance(citation, str) or citation not in self._inspected:
                raise ValueError("Cite a contract record inspected in this episode.")
            parameters["citation"] = citation
        return super()._submit(action, **parameters)

    def _grade(self, component, edit, evidence, *, factor=None, citation=None):
        return self._layout.grade(
            self._member, component, edit, evidence, factor=factor, citation=citation
        )


class GoverningEnv(TelemetryEnv):
    """Localize one export, inspect its schema-selected contract, and submit a cited repair."""

    _repair_type = GoverningRepairEnv
    _batch_for_member = staticmethod(_resolved_batch)
    _load_context = staticmethod(_context)


def reference_repair(env, initial):
    """Positive control that follows only pointers and contracts visible in the episode."""
    report = record = initial["data"]
    route, trace = [], []
    while record["links"]:
        if record["kind"] == "binding":
            binding = record["candidates"]
        if record["kind"] == "source":
            source = record
            link = next(x for x in record["links"] if x["effective_rule"] == record["component"])
        else:
            link = next(x for x in record["links"] if x["key"] == record["selector"])
        step = transition(env, dict(type="inspect", component=link["component"]))
        route.append(link["component"])
        trace.append(step)
        record = step["observation"]["data"]

    scope = "shared" if record["expected"] == report["expected"] else "local"
    option = next(x for x in record["contract_options"] if x["schema"] == record["active_schema"])
    citation = option["component"]
    step = transition(env, dict(type="inspect", component=citation))
    route.append(citation)
    trace.append(step)
    contract = step["observation"]["data"]["contract"]
    required = "divide" if contract["input_unit"] == contract["fine_unit"] else "multiply"
    edit = "factor" if source["operation"] == required else required
    action = dict(
        type="submit", component=binding[scope], evidence=route, edit=edit, citation=citation
    )
    if edit == "factor":
        action["factor"] = contract["fine_per_coarse"]
    step = transition(env, action)
    trace.append(step)
    grade = step["observation"]["data"]
    return dict(
        scope=scope,
        edit=edit,
        factor=action.get("factor"),
        citation=citation,
        route=route,
        trace=trace,
        grade=grade,
        success=grade["passed"],
    )
