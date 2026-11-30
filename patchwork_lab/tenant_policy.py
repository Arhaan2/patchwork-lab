"""Apply the released investigation and ownership policies to synthetic export audits."""

from . import consumer_learning, revision_learning
from .scale_study import digest
from .transfer_study import CHECKPOINTS, run_repair


class TenantInvestigator(consumer_learning.Investigator):
    def select(self, record):
        # Tenant manifests have ordinary selectors. The effective-rule edge on
        # the source is the same relationship learned in the level-eight study.
        if record["kind"] == "source":
            return super().select(record)
        return revision_learning.Investigator.select(self, record)

    def select_edit(self):
        # Both agents receive the same bounded defensive edit. This pilot
        # measures transfer of their learned investigation and patch placement.
        return "tenant_only"

    def patch(self, report, binding, consumer):
        # These manifests cover the same input batch and requesting tenant.
        # Comparing memberships makes the old owner feature independent of row order.
        target = {"expected": frozenset(report["expected"])}
        inheritor = {"expected": frozenset(consumer["expected"])}
        scope, edit = super().patch(target, binding, inheritor)
        return scope, {"edit": edit, "citation": consumer["component"]}


def repair(env, initial, model):
    """Select records and a binding from public observations using one frozen checkpoint."""
    if digest(model) not in CHECKPOINTS.values():
        raise ValueError("Use a released level-eight or scale-trained repair checkpoint.")
    return run_repair(env, initial, TenantInvestigator(model["policy"], "trained"))
