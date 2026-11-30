"""Offline policy-repair fixtures for tenant-scoped exports of synthetic record IDs."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from functools import lru_cache

from .consumer_env import MEMBERS
from .group_choice_env import GroupChoiceEnv, _cohorts_for_batch
from .localization_env import EXPORTS
from .registry_env import RegistryEnv

TENANT_VERSION = "patchwork-tenant-isolation-1"
LEVELS = ("audit", "catalog", "dataset", "manifest", "pipeline", "binding", "source", "consumer")
EDITS = ("catalog", "tenant_only", "exclude_all")


def _digest(seed, domain):
    return hashlib.sha256(f"{TENANT_VERSION}/{seed}/{domain}".encode()).digest()


@dataclass(frozen=True)
class Fixture:
    batch: str
    tenant: str
    partner: str
    records: tuple[tuple[str, str], ...]
    # Per-owner issuance manifests are populated before any export policy runs.
    issued: dict[str, frozenset[str]]

    def expected(self, owners):
        authorized = frozenset.union(*(self.issued[owner] for owner in owners))
        return [record for record, _ in self.records if record in authorized]

    def emit(self, owner, policy):
        if policy == "tenant_only":
            return [record for record, tenant in self.records if tenant == owner]
        if policy == "catalog":
            return [
                record for record, tenant in self.records if tenant in (self.tenant, self.partner)
            ]
        if policy == "exclude_all":
            return []
        raise ValueError("Choose a policy offered by the source record.")

    def public_records(self):
        return [dict(id=record, tenant=tenant) for record, tenant in self.records]


@lru_cache(maxsize=8)
def _fixtures(seed):
    rng = random.Random(_digest(seed, "authorized exports"))
    owners = [f"tenant-{code:04x}" for code in rng.sample(range(2**16), 3)]
    fixtures = []
    # Mixed batches exercise every tenant as requester. Additional cases contain
    # only the requester's rows, only other rows, or no rows.
    rosters = ((0, 0, 1, 2), (0, 1, 2, 2), (0, 0, 1, 1, 2), (0, 0), (1, 2), ())
    for i, offsets in enumerate(rosters):
        issued = {owner: set() for owner in owners}
        records = []
        for j, offset in enumerate(offsets):
            tenant = owners[(i + offset) % len(owners)]
            record = f"row-{i + 1}-{j + 1}-{rng.randrange(0x10000):04x}"
            issued[tenant].add(record)
            records.append((record, tenant))
        rng.shuffle(records)
        fixtures.append(
            Fixture(
                batch=f"batch-{i + 1}",
                tenant=owners[i % 3],
                partner=owners[(i + 1) % 3],
                records=tuple(records),
                issued={t: frozenset(ids) for t, ids in issued.items()},
            )
        )
    return tuple(fixtures)


@dataclass(frozen=True, slots=True)
class _AuditedExport:
    component: str
    expected: tuple[str, ...]
    actual: tuple[str, ...]

    def outputs(self, batch):
        return list(self.expected), list(self.actual)

    def fails(self, batch):
        return self.expected != self.actual


@dataclass(frozen=True)
class _Batch:
    request: str
    exports: tuple[_AuditedExport, ...]
    target: _AuditedExport

    @property
    def expected(self):
        return list(self.target.expected)

    @property
    def actual(self):
        return list(self.target.actual)


@lru_cache(maxsize=8)
def _batch(seed):
    rng = random.Random(_digest(seed, "export manifest"))
    incident = _fixtures(seed)[0]
    expected = tuple(incident.expected((incident.tenant,)))
    results = {
        rule: tuple(incident.emit(incident.tenant, rule)) for rule in ("tenant_only", "catalog")
    }
    target_index = rng.randrange(EXPORTS)
    exports = tuple(
        _AuditedExport(
            f"export-{code:08x}",
            expected,
            results["catalog" if i == target_index else "tenant_only"],
        )
        for i, code in enumerate(rng.sample(range(2**32), EXPORTS))
    )
    return _Batch(incident.batch, exports, exports[target_index])


@lru_cache(maxsize=8)
def _context(seed):
    return _cohorts_for_batch(seed, _batch(seed))


def _destinations(component):
    return {"shared": f"catalog/{component}.policy", "local": f"overrides/{component}.policy"}


class TenantLayout:
    """Materialize only opened branches of the synthetic export's audit record tree."""

    def __init__(self, seed):
        self.seed = seed
        self.target = _batch(seed).target.component
        self.local_member = MEMBERS[_digest(seed, "delegation")[0] % 2]
        self.paths = {}
        path = ()
        self.route = []
        for _ in LEVELS:
            links, selected = self._links(path)
            active = links[selected]["component"]
            self.route.append(active)
            path = self.paths[active]
        self.consumers = {
            "target": self.target,
            "inheriting": self.route[-1],
            "isolated": next(link["component"] for link in links if link["component"] != active),
        }
        self.report = self._read((), MEMBERS[0])

    def _component(self, path):
        if not path:
            return self.target
        component = f"{LEVELS[len(path) - 1]}-{_digest(self.seed, path)[:6].hex()}"
        self.paths[component] = path
        return component

    def _links(self, path):
        rng = random.Random(_digest(self.seed, ("links", path)))
        keys = rng.sample(range(2**32), rng.randint(2, 4))
        links = [
            dict(key=f"ref-{key:08x}", component=self._component((*path, index)))
            for index, key in enumerate(keys)
        ]
        return links, rng.randrange(len(links))

    def read(self, component, member):
        return self._read(self.paths[component], member)

    def _read(self, path, member):
        depth = len(path)
        kind = LEVELS[depth - 1] if depth else "export"
        component = self._component(path)
        record = dict(kind=kind, component=component, links=[], selector=None, selector_name=None)
        incident = _fixtures(self.seed)[0]
        if kind == "consumer":
            siblings, inherited = self._links(path[:-1])
            inherits = siblings[inherited]["component"] == component
            owner = incident.tenant if inherits else incident.partner
            delegated = [incident.partner] if inherits and member == self.local_member else []
            record.update(
                consumer="inheriting" if inherits else "isolated",
                effective_rule=self._component(path[:-1]) if inherits else f"override-{component}",
                contract=dict(tenant=owner, delegated_tenants=delegated),
                expected=incident.expected((owner, *delegated)),
                summary="The consumer manifest lists the tenant and any delegated tenant.",
            )
            return record

        links, selected = self._links(path)
        record.update(links=links)
        if kind == "source":
            for index, link in enumerate(links):
                link["effective_rule"] = (
                    component if index == selected else f"override-{link['component']}"
                )
            record.update(
                policy="catalog",
                available_edits=list(EDITS),
                summary=(
                    "The installed policy includes the requesting tenant and a catalog partner."
                ),
            )
        else:
            record.update(selector=links[selected]["key"], selector_name=f"{LEVELS[depth]}_ref")
            if kind == "export":
                record.update(
                    version=TENANT_VERSION,
                    investigation_levels=len(LEVELS),
                    actual=incident.emit(incident.tenant, "catalog"),
                    expected=incident.expected((incident.tenant,)),
                    fixture=dict(
                        batch=incident.batch,
                        tenant=incident.tenant,
                        records=incident.public_records(),
                    ),
                    summary="The isolation audit found an extra tenant’s record in the export.",
                )
            elif kind == "audit":
                expected = set(incident.expected((incident.tenant,)))
                record.update(
                    batch=incident.batch,
                    unexpected_ids=[
                        row
                        for row in incident.emit(incident.tenant, "catalog")
                        if row not in expected
                    ],
                    summary="The audit lists each returned ID absent from the issued manifest.",
                )
            elif kind == "catalog":
                record.update(
                    catalog_tenants=[incident.tenant, incident.partner],
                    summary="The catalog groups these two tenants for storage.",
                )
            elif kind == "dataset":
                record.update(
                    batch=incident.batch,
                    records=incident.public_records(),
                    summary="The dataset inventory records the owning tenant of each row.",
                )
            elif kind == "manifest":
                record.update(
                    contract=dict(tenant=incident.tenant, delegated_tenants=[]),
                    summary="The export manifest authorizes only the requesting tenant.",
                )
            elif kind == "pipeline":
                record["summary"] = (
                    "This export reads dataset rows through the linked policy binding."
                )
            elif kind == "binding":
                route_binding = self.route[depth - 1]
                name = self.target if component == route_binding else component
                record.update(
                    candidates=_destinations(name),
                    summary="The export inherits a shared policy and accepts a local override.",
                )
        return record

    def grade(self, member, component, edit, evidence, citation):
        destinations = _destinations(self.target)
        if component not in destinations.values():
            raise ValueError("Choose the shared policy or local override from the export binding.")
        if edit not in EDITS:
            raise ValueError("Choose a policy offered by the source record.")
        scope = "local" if component == destinations["local"] else "shared"
        delegated = member == self.local_member
        rows = []
        for consumer in ("target", "inheriting", "isolated"):
            for fixture in _fixtures(self.seed):
                owner = fixture.partner if consumer == "isolated" else fixture.tenant
                grants = [fixture.partner] if consumer == "inheriting" and delegated else []
                allowed = [owner, *grants]
                installed = "tenant_only" if consumer == "isolated" else "catalog"
                affected = consumer == "target" or (consumer == "inheriting" and scope == "shared")
                policy = edit if affected else installed
                rows.append(
                    dict(
                        consumer=consumer,
                        component=self.consumers[consumer],
                        batch=fixture.batch,
                        tenant=owner,
                        allowed_tenants=allowed,
                        records=fixture.public_records(),
                        expected=fixture.expected(allowed),
                        before=fixture.emit(owner, installed),
                        after=fixture.emit(owner, policy),
                        policy_before=installed,
                        policy_after=policy,
                    )
                )
        expected_scope = "local" if delegated else "shared"
        return self._grade_rows(rows, scope, expected_scope, edit, evidence, citation)

    def _grade_rows(self, rows, scope, expected_scope, edit, evidence, citation):
        """Compare ordered outputs with issuance manifests and verify inspected evidence."""
        failures = sum(row["after"] != row["expected"] for row in rows)
        regressions = 0
        for peer in ("inheriting", "isolated"):
            cases = [row for row in rows if row["consumer"] == peer]
            previously_healthy = all(row["before"] == row["expected"] for row in cases)
            regressions += previously_healthy and any(
                row["after"] != row["expected"] for row in cases
            )
        complete = list(evidence) == self.route
        cited = citation == self.route[-1] and citation in evidence
        return dict(
            passed=not failures and complete and cited,
            scope=scope,
            expected_scope=expected_scope,
            scope_correct=scope == expected_scope,
            edit=edit,
            checks=len(rows),
            failures=failures,
            sibling_regressions=regressions,
            baseline_failures=sum(row["before"] != row["expected"] for row in rows),
            authorized_expected=sum(len(row["expected"]) for row in rows),
            authorized_retained=sum(len(set(row["after"]) & set(row["expected"])) for row in rows),
            foreign_before=sum(len(set(row["before"]) - set(row["expected"])) for row in rows),
            foreign_after=sum(len(set(row["after"]) - set(row["expected"])) for row in rows),
            active_route=self.route.copy(),
            evidence=list(evidence),
            evidence_complete=complete,
            expected_contract=self.route[-1],
            cited_contract=citation,
            citation_correct=cited,
            verifications=rows,
        )


@lru_cache(maxsize=4)
def _layout(seed):
    return TenantLayout(seed)


class TenantRepairEnv(RegistryEnv):
    _load_layout = staticmethod(_layout)

    def _submit(self, action, **parameters):
        citation = action.get("citation")
        if not isinstance(citation, str) or citation not in self._inspected:
            raise ValueError("Cite a consumer contract inspected during this investigation.")
        return super()._submit(action, citation=citation, **parameters)

    def _grade(self, component, edit, evidence, *, citation):
        return self._layout.grade(self._member, component, edit, evidence, citation)


class TenantEnv(GroupChoiceEnv):
    """Locate the audited export, inspect its policy and repair the selected binding."""

    _repair_type = TenantRepairEnv
    _load_batch = staticmethod(_batch)
    _load_context = staticmethod(_context)
    _request_field = "batch"
