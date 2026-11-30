"""Native isolation repairs must preserve tenant grants and positive export behavior."""

import pytest

from patchwork_lab.localization_study import transition
from patchwork_lab.tenant_env import TenantEnv


def open_export(env, seed, member):
    opening, _ = env.reset(seed, member)
    view = opening
    while len(view["data"]["candidates"]) > 1:
        view = transition(env, {"type": "check_group", "group": "half"})["observation"]
    initial = transition(env, {"type": "select_export", "component": view["data"]["candidates"][0]})
    assert initial["observation"]["event"] == "report"
    return opening, initial["observation"]


def investigate(seed, member):
    env = TenantEnv()
    opening, report = open_export(env, seed, member)
    rec = report["data"]
    steps = []
    while rec["links"]:
        if rec["kind"] == "source":
            link = next(link for link in rec["links"] if link["effective_rule"] == rec["component"])
        else:
            link = next(link for link in rec["links"] if link["key"] == rec["selector"])
        action = dict(type="inspect", component=link["component"])
        step = transition(env, action)
        assert step["observation"]["event"] == "inspection"
        rec = step["observation"]["data"]
        steps.append(step)
    return env, opening, report, steps


def patch(seed, member, edit="tenant_only", swap=False, bad_citation=False):
    env, opening, report, steps = investigate(seed, member)
    records = [s["observation"]["data"] for s in steps]
    binding = next(r for r in records if r["kind"] == "binding")
    consumer = records[-1]
    shared = consumer["expected"] == report["data"]["expected"]
    scope = "shared" if shared != swap else "local"
    evidence = [r["component"] for r in records]
    action = dict(
        type="submit",
        component=binding["candidates"][scope],
        edit=edit,
        citation=evidence[0 if bad_citation else -1],
        evidence=evidence,
    )
    submitted = transition(env, action)
    assert submitted["terminated"] and not submitted["truncated"]
    assert submitted["info"]["steps"] == 9
    return opening, report, steps, submitted


@pytest.mark.parametrize("seed", [45100, 45101, 45102])
def test_matched_pair_replays_both_repairs_and_preserves_the_complete_manifests(seed):
    members = [patch(seed, member) for member in ("a", "b")]
    a, b = members
    assert a[:2] == b[:2] and a[2][:-1] == b[2][:-1]
    assert len(set(a[0]["data"]["exports"])) == 1000
    assert a[1]["data"]["expected"] != a[1]["data"]["actual"]
    incident = a[1]["data"]
    audit, catalog, dataset, manifest = [s["observation"]["data"] for s in a[2][:4]]
    unexpected = set(incident["actual"]) - set(incident["expected"])
    assert set(audit["unexpected_ids"]) == unexpected
    assert all(
        r["tenant"] in catalog["catalog_tenants"] and r["tenant"] != manifest["contract"]["tenant"]
        for r in dataset["records"]
        if r["id"] in unexpected
    )
    assert a[2][-1]["action"] == b[2][-1]["action"]
    assert (
        a[2][-1]["observation"]["data"]["expected"] != b[2][-1]["observation"]["data"]["expected"]
    )
    scopes = set()
    for member, episode in zip(("a", "b"), members, strict=True):
        opening, _, steps, terminal = episode
        g = terminal["observation"]["data"]
        scopes.add(g["scope"])
        assert g["passed"] and terminal["reward"] == 1
        assert g["scope_correct"] and g["citation_correct"] and g["evidence_complete"]
        assert g["checks"] == len(g["verifications"]) == 18
        assert g["foreign_after"] == g["failures"] == g["sibling_regressions"] == 0
        assert g["foreign_before"] > 0 and g["authorized_expected"] == g["authorized_retained"] > 0
        assert {r["consumer"] for r in g["verifications"]} == {"target", "inheriting", "isolated"}
        assert len({r["tenant"] for r in g["verifications"]}) == 3
        for r in g["verifications"]:
            # Compute the exact authorized IDs a second way, from the independently
            # exposed record owners and the consumer's grants.
            assert (
                [
                    record["id"]
                    for record in r["records"]
                    if record["tenant"] in r["allowed_tenants"]
                ]
                == r["after"]
                == r["expected"]
            )
            if r["consumer"] == "isolated":
                assert r["before"] == r["after"]
                source = steps[-2]["observation"]["data"]
                assert r["component"] in [
                    link["component"]
                    for link in source["links"]
                    if link["effective_rule"] != source["component"]
                ]
            if r["consumer"] == "inheriting":
                assert r["component"] == g["cited_contract"]
            if r["consumer"] == "inheriting" and g["scope"] == "local":
                assert r["before"] == r["after"] and len(r["allowed_tenants"]) == 2
        env = TenantEnv()
        assert open_export(env, seed, member)[0] == opening
        for step in [*steps, terminal]:
            assert transition(env, step["action"]) == step
    assert scopes == {"shared", "local"}


def test_wrong_scope_has_distinct_observable_consequences():
    outcomes = [patch(45103, m, swap=True)[-1]["observation"]["data"] for m in ("a", "b")]
    for g in outcomes:
        assert not g["passed"] and not g["scope_correct"] and g["citation_correct"]
        if g["scope"] == "local":
            assert g["foreign_after"] > 0 and g["sibling_regressions"] == 0
            assert g["authorized_retained"] == g["authorized_expected"]
        else:
            assert g["foreign_after"] == 0 and g["sibling_regressions"] == 1
            assert g["authorized_retained"] < g["authorized_expected"]


@pytest.mark.parametrize("edit", ["catalog", "exclude_all"])
def test_native_negative_controls_require_positive_and_negative_cases(edit):
    g = patch(45104, "a", edit=edit)[-1]["observation"]["data"]
    assert g["scope_correct"] and g["citation_correct"] and not g["passed"]
    if edit == "catalog":
        assert g["foreign_after"] == g["foreign_before"] > 0
    else:
        assert g["foreign_after"] == 0 and g["authorized_retained"] < g["authorized_expected"]


def test_policy_needs_inspected_active_evidence_and_a_consumer_citation():
    g = patch(45105, "b", bad_citation=True)[-1]["observation"]["data"]
    assert g["failures"] == 0 and not g["citation_correct"] and not g["passed"]
    env, _, _, steps = investigate(45105, "b")
    binding = next(
        s["observation"]["data"] for s in steps if s["observation"]["data"]["kind"] == "binding"
    )
    route = [s["action"]["component"] for s in steps]
    result = transition(
        env,
        dict(
            type="submit",
            component=binding["candidates"]["local"],
            edit="tenant_only",
            evidence=route[:-2] + route[-1:],
            citation=route[-1],
        ),
    )
    assert not result["observation"]["data"]["evidence_complete"] and result["reward"] == -1


def test_inaccessible_and_exhausted_inspections_are_native_failures():
    env = TenantEnv(budget=2)
    open_export(env, 45106, "a")
    step = transition(env, {"type": "inspect", "component": "unknown-contract"})
    assert step["observation"]["event"] == "error" and not step["truncated"]
    step = transition(env, {"type": "inspect", "component": "unknown-contract"})
    assert step["truncated"] and not step["terminated"]
    with pytest.raises(RuntimeError, match="reset"):
        env.step({"type": "inspect", "component": "unknown-contract"})
