"""Evaluate generated converter source and numeric edits under the same governing contracts."""

from .governing_env import GoverningEnv, GoverningRepairEnv
from .telemetry_stream.source_program import SourceProgram


class SourcePatchRepairEnv(GoverningRepairEnv):
    def _submit(self, action):
        if action.get("edit") == "source":
            return super()._submit(action, source=action.get("source"))
        return super()._submit(action)

    def _grade(self, component, edit, evidence, *, factor=None, citation=None, source=None):
        if edit == "source":
            return self._layout.grade(
                self._member,
                component,
                edit,
                evidence,
                citation=citation,
                program=SourceProgram.parse(source),
            )
        return super()._grade(component, edit, evidence, factor=factor, citation=citation)


class SourcePatchEnv(GoverningEnv):
    """Accept a complete arithmetic convert(reading) module at the selected binding."""

    _repair_type = SourcePatchRepairEnv
