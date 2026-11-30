"""Find an underinclusive synthetic export with batch checks before opening its source."""

from . import grant_policy, grant_repo

GROUP_BUDGET = 10
UNNAMED_REPORT = (
    "Approved partner records are missing from a nightly export. "
    "The owner still receives its own records. Keep current partner grants working "
    "and exclude revoked grants and unrelated records."
)


class GroupAudit:
    """Public inventory and one mismatch bit per group. Selection closes the audit."""

    def __init__(self, routes, execute_group, *, budget=GROUP_BUDGET, partner_routes=None):
        if not isinstance(budget, int) or budget < 1:
            raise ValueError("group check budget must be a positive integer")
        self.routes = tuple(sorted(routes))
        self.partner_routes = None if partner_routes is None else tuple(sorted(partner_routes))
        self._budget = budget
        self.report = UNNAMED_REPORT
        self._inventory = frozenset(self.routes)
        self._candidates = self._inventory
        self._execute_group = execute_group
        self._steps = []
        self._selected = None

    @property
    def remaining(self):
        return self._budget - len(self._steps)

    @property
    def selected(self):
        return self._selected

    @property
    def steps(self):
        return [dict(step) for step in self._steps]

    def check(self, routes):
        if self._selected is not None:
            raise RuntimeError("the group audit is closed")
        if self.remaining == 0:
            raise grant_repo.BudgetExhausted("the group check budget has been spent")
        group = tuple(routes)
        subset = frozenset(group)
        if not subset or len(group) != len(subset) or not subset <= self._inventory:
            raise ValueError("select a nonempty group of distinct routes from the inventory")
        mismatch = self._execute_group(group)
        before = len(self._candidates)
        if mismatch:
            self._candidates = self._candidates.intersection(subset)
        else:
            self._candidates = self._candidates.difference(subset)
        self._steps.append(
            {
                "number": len(self._steps) + 1,
                "before": before,
                "checked": len(group),
                "first": min(group),
                "last": max(group),
                "mismatch": mismatch,
                "after": len(self._candidates),
            }
        )
        return mismatch

    def select(self, route):
        if self._selected is not None:
            raise RuntimeError("an endpoint has already been selected")
        if route not in self._inventory:
            raise ValueError("choose one route from the inventory")
        self._selected = route


def balanced_halving(audit):
    candidates = audit.routes
    while len(candidates) > 1 and audit.remaining:
        half = len(candidates) // 2
        if audit.check(candidates[:half]):
            candidates = candidates[:half]
        else:
            candidates = candidates[half:]
    if len(candidates) == 1:
        audit.select(candidates[0])


def rollout(
    checkpoint,
    seed,
    member,
    arm,
    *,
    locator=balanced_halving,
    endpoint_count=grant_repo.ENDPOINTS,
    group_budget=GROUP_BUDGET,
    split="test",
):
    """Run each arm independently; only the endpoint selected in this run opens its source."""
    if arm not in ("named", "unnamed"):
        raise ValueError("choose the named or unnamed arm")
    strategy = grant_policy.frozen_strategy(checkpoint)
    case = grant_repo.generate(seed, member, split=split, endpoint_count=endpoint_count)
    audit = GroupAudit(
        case.routes, case.audit_exports, budget=group_budget, partner_routes=case.partner_routes
    )
    if arm == "named":
        report = case.report
        audit.select(case.reported_route)
    else:
        report = audit.report
        try:
            locator(audit)
        except grant_repo.BudgetExhausted:
            # No source session opens if the policy has spent its checks without selecting.
            pass

    if audit.selected is None:
        # The private grader runs on unchanged source, without exposing a route to the agent.
        episode = dict(
            seed=seed,
            member=member,
            actions=0,
            hint=None,
            grade=case.grade(case.session()),
            patch="",
            path=None,
            steps=[],
            strategy=strategy,
        )
        repair_report = None
    else:
        session = case.selected_session(audit.selected, grant_policy.BUDGET)
        repair_report = session.report
        episode = grant_policy.run_session(checkpoint, case, session, member, strategy)
    located = audit.selected == case.reported_route
    correct_layer = episode["path"] == case.fault_path
    success = located and episode["grade"]["passed"]
    stage = None
    if not located:
        stage = "localization"
    elif not success:
        stage = "repair" if correct_layer else "trace"
    steps = audit.steps
    episode.update(
        arm=arm,
        report=report,
        repair_report=repair_report,
        selected_route=audit.selected,
        located=located,
        correct_layer=correct_layer,
        fault_kind=case.fault_kind,
        topology=case.topology,
        group_checks=len(steps),
        endpoint_executions=sum(s["checked"] for s in steps),
        group_steps=steps,
        success=success,
        failure_stage=stage,
    )
    return episode
