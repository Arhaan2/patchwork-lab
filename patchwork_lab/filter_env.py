"""Write record predicates against paired synthetic export grants."""

from functools import lru_cache

from . import tenant_env as tenant
from .consumer_env import MEMBERS
from .filter_program import FilterProgram
from .group_choice_env import _cohorts_for_batch

FILTER_VERSION = "patchwork-filter-writing-1"
INSTALLED_SOURCE = "def include(owner, requester, grants):\n    return True\n"
SUPPLIED_SOURCE = "def include(owner, requester, grants):\n    return owner == requester\n"


def _audit_rows(fixture):
    # This audit samples own and unrelated rows. The same incident is observable
    # under both contracts. Grading uses the full batches, including partner rows.
    return [(record, owner) for record, owner in fixture.records if owner != fixture.partner]


@lru_cache(maxsize=8)
def _batch(seed):
    original = tenant._batch(seed)
    fixture = tenant._fixtures(seed)[0]
    observed = tuple(record for record, _ in _audit_rows(fixture))
    expected = tuple(fixture.expected([fixture.tenant]))
    exports = tuple(
        tenant._AuditedExport(e.component, expected, observed if e is original.target else expected)
        for e in original.exports
    )
    return tenant._Batch(fixture.batch, exports, next(e for e in exports if e.fails(fixture.batch)))


@lru_cache(maxsize=8)
def _context(seed):
    return _cohorts_for_batch(seed, _batch(seed))


class FilterLayout(tenant.TenantLayout):
    def __init__(self, seed):
        # Each adjacent pair of layouts has one of each scope, in seeded order.
        order = tenant._digest(seed // 2, "scope")[0]
        self.expected_scope = ("shared", "local")[(seed ^ order) % 2]
        self.granted_member = MEMBERS[tenant._digest(seed, "target grant")[0] % 2]
        super().__init__(seed)

    def _contract(self, fixture, role, member):
        if role == "isolated":
            return fixture.partner, [], []
        if role == "inheriting" and self.expected_scope == "local":
            # A catalog-wide reporting consumer is authorized separately through
            # its standing catalog manifest, independent of per-request grants.
            standing = [owner for owner in fixture.issued if owner != fixture.tenant]
            return fixture.tenant, [], standing
        return fixture.tenant, [fixture.partner] if member == self.granted_member else [], []

    def _read(self, path, member):
        record = super()._read(path, member)
        kind = record["kind"]
        fixture = tenant._fixtures(self.seed)[0]
        audit = _audit_rows(fixture)
        if kind == "export":
            record.update(
                actual=[rid for rid, _ in audit],
                version=FILTER_VERSION,
                summary="The incident sample contains a row from an unrelated tenant.",
            )
            record["fixture"]["records"] = [dict(id=rid, tenant=owner) for rid, owner in audit]
        elif kind == "audit":
            expected = set(fixture.expected([fixture.tenant]))
            record["unexpected_ids"] = [rid for rid, _ in audit if rid not in expected]
        elif kind == "catalog":
            record.update(
                catalog_tenants=list(fixture.issued),
                summary="These three owners share storage in the synthetic catalog.",
            )
        elif kind == "source":
            record.update(
                policy="catalog_all",
                source=INSTALLED_SOURCE,
                available_edits=["source", "tenant_only"],
                summary=(
                    "The installed filter returns every catalog row. A replacement receives "
                    "the row owner, requesting tenant and explicit per-request grants."
                ),
            )
        elif kind in ("manifest", "consumer"):
            role = "target" if kind == "manifest" else record["consumer"]
            owner, grants, standing = self._contract(fixture, role, member)
            record["contract"] = dict(
                tenant=owner, delegated_tenants=grants, catalog_entitlements=standing
            )
            record["summary"] = (
                "The manifest distinguishes the requesting tenant, explicit partner grants "
                "and standing catalog entitlements."
            )
            if kind == "consumer":
                allowed = set(fixture.expected([owner, *grants, *standing]))
                record["expected"] = [rid for rid, _ in audit if rid in allowed]
        return record

    def grade(self, member, component, edit, evidence, citation, program=None):
        destinations = tenant._destinations(self.target)
        if component not in destinations.values():
            raise ValueError("Choose a policy binding offered by the export.")
        if edit not in ("source", "tenant_only") or (edit == "source") != (program is not None):
            raise ValueError("Submit filter source or select the supplied tenant_only edit.")
        scope = "local" if component == destinations["local"] else "shared"
        rows = []
        for role, export in self.consumers.items():
            for fixture in tenant._fixtures(self.seed):
                owner, grants, standing = self._contract(fixture, role, member)
                allowed = [owner, *grants, *standing]
                isolated = role == "isolated"
                installed = "tenant_only" if isolated else "catalog_all"
                before = (
                    fixture.emit(owner, installed) if isolated else [r for r, _ in fixture.records]
                )
                after, applied = before, installed
                if role == "target" or (role == "inheriting" and scope == "shared"):
                    if edit == "tenant_only":
                        after, applied = fixture.emit(owner, edit), edit
                    elif program.error is None:
                        after, applied = program.select(fixture, owner, grants), edit
                    # Invalid modules fail installation. The recorded output still
                    # comes from the installed policy in that case.
                rows.append(
                    dict(
                        consumer=role,
                        component=export,
                        batch=fixture.batch,
                        tenant=owner,
                        partner=fixture.tenant if isolated else fixture.partner,
                        grants=grants,
                        catalog_entitlements=standing,
                        allowed_tenants=allowed,
                        records=fixture.public_records(),
                        expected=fixture.expected(allowed),
                        before=before,
                        after=after,
                        policy_before=installed,
                        policy_after=applied,
                    )
                )
        grade = self._grade_rows(rows, scope, self.expected_scope, edit, evidence, citation)
        grade.update(
            target_partner_granted=member == self.granted_member,
            source_before=INSTALLED_SOURCE,
            source_after=program.source if program is not None else SUPPLIED_SOURCE,
            source_valid=program.error is None if program is not None else True,
            source_error=program.error if program is not None else None,
        )
        grade["passed"] = grade["passed"] and grade["scope_correct"] and grade["source_valid"]
        return grade


@lru_cache(maxsize=4)
def _layout(seed):
    return FilterLayout(seed)


class FilterRepairEnv(tenant.TenantRepairEnv):
    _load_layout = staticmethod(_layout)

    def _submit(self, action):
        if action.get("edit") == "source":
            return super()._submit(action, source=action.get("source"))
        return super()._submit(action)

    def _grade(self, component, edit, evidence, *, citation, source=None):
        program = FilterProgram.parse(source) if edit == "source" else None
        return self._layout.grade(self._member, component, edit, evidence, citation, program)


class FilterEnv(tenant.TenantEnv):
    """Locate an audited synthetic export, trace its grants and submit a bounded filter."""

    _load_batch = staticmethod(_batch)
    _load_context = staticmethod(_context)
    _repair_type = FilterRepairEnv
