"""Native paired counterfactuals, permission checks and restricted filter syntax."""

import pytest

from patchwork_lab.filter_env import INSTALLED_SOURCE, SUPPLIED_SOURCE, FilterEnv
from patchwork_lab.localization_study import transition

HEADER = "def include(owner, requester, grants):\n    return "
CORRECT = HEADER + "not (requester != owner and owner not in grants)\n"


def submit(seed, member, *, source=CORRECT, swap=False):
    env = FilterEnv()
    initial, _ = env.reset(seed, member)
    view = initial
    while len(view["data"]["candidates"]) > 1:
        view = transition(env, {"type": "check_group", "group": "half"})["observation"]
    selected = view["data"]["candidates"][0]
    report = transition(env, {"type": "select_export", "component": selected})["observation"]
    records = []
    record = report["data"]
    while links := record["links"]:
        if record["kind"] == "source":
            link = next(i for i in links if i["effective_rule"] == record["component"])
        else:
            link = next(i for i in links if i["key"] == record["selector"])
        step = transition(env, dict(type="inspect", component=link["component"]))
        assert step["observation"]["event"] == "inspection"
        record = step["observation"]["data"]
        records.append(record)
    binding = next(r["candidates"] for r in records if r["kind"] == "binding")
    same = set(record["expected"]) == set(report["data"]["expected"])
    scope = "shared" if same != swap else "local"
    fields = {"edit": "tenant_only"} if source is None else {"edit": "source", "source": source}
    result = transition(
        env,
        dict(
            type="submit",
            component=binding[scope],
            citation=record["component"],
            evidence=[r["component"] for r in records],
            **fields,
        ),
    )
    assert result["terminated"] and not result["truncated"] and result["info"]["steps"] == 9
    assert result["observation"]["event"] == "submission"
    return initial, report, records, result["observation"]["data"]


def test_identical_incident_opposite_grants_independent_patch_scope():
    combinations = set()
    for seed in (46500, 46501):
        a, b = [submit(seed, member) for member in ("a", "b")]
        assert a[:2] == b[:2] and a[2][:3] == b[2][:3]
        for a_rec, b_rec in zip(a[2], b[2], strict=True):
            assert a_rec["component"] == b_rec["component"]
        assert a[2][3]["contract"] != b[2][3]["contract"]
        ga, gb = a[-1], b[-1]
        assert ga["scope"] == gb["scope"]
        assert ga["target_partner_granted"] != gb["target_partner_granted"]
        for g in (ga, gb):
            combinations.add((g["scope"], g["target_partner_granted"]))
            assert g["passed"] and g["evidence_complete"] and g["citation_correct"]
            assert g["checks"] == 18 and g["authorized_retained"] == g["authorized_expected"]
            assert g["sibling_regressions"] == g["foreign_after"] == 0
            assert g["source_after"] == CORRECT and g["source_valid"] and g["source_error"] is None
        partner_rows = 0
        for ra, rb in zip(ga["verifications"], gb["verifications"], strict=True):
            assert ra["before"] == rb["before"] and ra["records"] == rb["records"]
            for r in (ra, rb):
                expected = [x["id"] for x in r["records"] if x["tenant"] in r["allowed_tenants"]]
                assert r["after"] == r["expected"] == expected
            if ra["consumer"] == "target":
                for row in ra["records"]:
                    if row["tenant"] == ra["partner"]:
                        partner_rows += 1
                        assert (row["id"] in ra["after"]) == ga["target_partner_granted"]
                        assert (row["id"] in rb["after"]) == gb["target_partner_granted"]
        assert partner_rows > 0
    assert len(combinations) == 4


def test_supplied_filter_is_the_same_own_only_predicate_in_both_arms():
    for member in ("a", "b"):
        supplied = submit(46500, member, source=None)[-1]
        written = submit(46500, member, source=SUPPLIED_SOURCE)[-1]
        assert supplied["source_after"] == written["source_after"] == SUPPLIED_SOURCE
        assert supplied["passed"] == written["passed"] == (not supplied["target_partner_granted"])
        for x, y in zip(supplied["verifications"], written["verifications"], strict=True):
            assert x["after"] == y["after"] and x["expected"] == y["expected"]


def test_a_correct_filter_applied_at_the_wrong_scope_has_a_behavioral_cost():
    rows = [submit(seed, "a", swap=True)[-1] for seed in (46500, 46501)]
    shared, local = sorted(rows, key=lambda g: g["scope"], reverse=True)
    assert all(not g["passed"] and not g["scope_correct"] and g["failures"] > 0 for g in rows)
    assert shared["scope"] == "shared" and shared["sibling_regressions"] == 1
    assert shared["authorized_retained"] < shared["authorized_expected"]
    assert local["scope"] == "local" and local["foreign_after"] > 0


@pytest.mark.parametrize(
    "source", ["", HEADER + "unknown", HEADER + "bool(owner)", HEADER + "True\0"]
)
def test_rejected_modules_keep_installed_behavior_and_failed_grade(source):
    grade = submit(46500, "b", source=source)[-1]
    assert not grade["passed"] and not grade["source_valid"] and grade["source_error"]
    assert grade["source_after"] == source
    assert all(row["after"] == row["before"] for row in grade["verifications"])


def test_unconditional_programs_fail_opposite_grader_checks():
    allow = submit(46500, "a", source=INSTALLED_SOURCE)[-1]
    deny = submit(46500, "a", source=HEADER + "False\n")[-1]
    assert (
        allow["foreign_after"] > 0 and allow["authorized_retained"] == allow["authorized_expected"]
    )
    assert deny["authorized_retained"] < deny["authorized_expected"] and deny["foreign_after"] == 0
    assert all(not g["passed"] and g["source_valid"] for g in (allow, deny))
