"""Check the actual generated source, authorization boundary, and public investigation tools."""

import json
import subprocess
import sys

import pytest

from patchwork_lab import grant_repo as world


def cases():
    return [world.generate(41000, m) for m in ("a", "b")]


def test_paired_repo_is_matched_with_one_underinclusive_defect_per_member():
    a, b = cases()
    sessions = [case.session() for case in (a, b)]
    assert a.report == b.report and a.fault_kind != b.fault_kind
    assert sorted((a.fault_kind, b.fault_kind)) == ["exporter", "loader"]
    assert sessions[0].hint is sessions[1].hint is None
    assert sessions[0].reproduce() == sessions[1].reproduce()
    assert sessions[0].reproduce()["actual"] == ["own"]
    assert sessions[0].list_files() == sessions[1].list_files()
    files = sessions[0].list_files()
    assert {p for p in files if a._files[p] != b._files[p]} == {
        a.fault_path,
        b.fault_path,
    }
    for case, session in zip((a, b), sessions, strict=True):
        assert case.session(True).hint == case.fault_path
        grade = case.grade(session)
        assert grade["target_passed"] is False
        assert grade["checks"]["current_partner"]["passed"] == 0
        assert grade["checks"]["healthy_endpoints"] == {"passed": 999, "total": 999}
        assert grade["regressions"] == 0


def test_source_search_traces_incident_route_and_heldout_wiring_changes():
    for seed in (41000, 41001):
        train, held = (world.generate(seed, "a", split=split) for split in ("train", "test"))
        assert train.topology != held.topology
        assert train.report == held.report
        s = held.session()
        report_route = held.report.split(" export ")[1].split(".")[0]
        [route_file] = s.search(report_route)
        code = s.read(route_file)
        assert f'"""{report_route}"""' in code and code.count("def handle_") == 25
        assert any("from app.adapters" in v for v in held._files.values())


@pytest.mark.parametrize("member", ["a", "b"])
def test_hidden_grade_accepts_equivalent_source_and_rejects_cross_session(member):
    case = world.generate(41001, member)
    session = case.session(True)
    source = session.read(session.hint)
    equivalent = {
        "loader": "return frozenset(org for org, allowed in entries if not not allowed)",
        "exporter": "return [r for r in rows if r[1] in partners or requester == r[1]]",
    }[case.fault_kind]
    assert session.patch(session.hint, source.splitlines()[-1].strip(), equivalent)
    result = case.grade(session)
    assert result["passed"] and result["regressions"] == 0
    for check in result["checks"].values():
        assert check["passed"] == check["total"] > 0
    with pytest.raises(ValueError, match="different repository"):
        world.generate(41001, member).grade(session)
    with pytest.raises(RuntimeError, match="submitted"):
        session.search("def")


def test_unconditional_export_is_graded_on_denied_partner_and_foreign_records():
    case = next(c for c in cases() if c.fault_kind == "exporter")
    session = case.session(True)
    source = session.read(session.hint)
    assert session.patch(session.hint, source.splitlines()[-1].strip(), "return [r for r in rows]")
    grade = case.grade(session)
    assert not grade["passed"] and grade["regressions"] == 0
    assert grade["checks"]["revoked_partner"]["passed"] == 0
    assert grade["checks"]["unrelated"]["passed"] == 0


@pytest.mark.parametrize(
    "replacement",
    [
        "return rows.copy()",
        "return [r for r in rows if print(r)]",
        "return [r for r in rows for _ in rows]",
        "return [row for row in rows if row[1] == requester]\n\nprint('outside')",
    ],
)
def test_unrecognized_code_never_executes(replacement):
    case = next(c for c in cases() if c.fault_kind == "exporter")
    session = case.session(True)
    installed = session.read(session.hint).splitlines()[-1].strip()
    assert not session.patch(session.hint, installed, replacement)
    assert not case.grade(session)["passed"]


def test_runtime_failure_is_a_failed_grade(monkeypatch):
    case = cases()[0]

    def fail(*args):
        raise ValueError("invalid candidate")

    monkeypatch.setattr(world._Runtime, "call", fail)
    grade = case.grade(case.session())
    assert not grade["passed"] and grade["regressions"] == 999 and grade["runtime_errors"] == 1003


def test_budget_and_materialized_route_runner(tmp_path):
    case = cases()[0]
    session = case.session(budget=1)
    report = session.reproduce()
    with pytest.raises(world.BudgetExhausted):
        session.list_files()
    directory = case.materialize(tmp_path / "checkout")
    commands = [sys.executable, "-B", str(directory / "run.py")]
    routes = subprocess.check_output([*commands, "--list"], cwd=directory, text=True).splitlines()
    assert len(routes) == len(set(routes)) == 1000
    args = [*commands, report["route"]]
    assert json.loads(subprocess.check_output(args, cwd=directory)) == report["actual"]
    with pytest.raises(ValueError, match="empty directory"):
        case.materialize(directory)
    file = directory / case.fault_path
    old, new = world.BODIES[world.EXPORTER if case.fault_kind == "exporter" else world.LOADER]
    file.write_text(file.read_text().replace(old, new))
    assert json.loads(subprocess.check_output(args, cwd=directory)) == report["expected"]


def test_editing_wrong_healthy_export_counts_regressions():
    case = next(c for c in cases() if c.fault_kind == "exporter")
    session = case.session()
    restrictive, inclusive = world.BODIES[world.EXPORTER]
    path = next(p for p in session.search("def export_rows(") if inclusive in session.read(p))
    assert path != case.fault_path
    assert session.patch(path, inclusive, restrictive)
    grade = case.grade(session)
    assert not grade["target_passed"]
    assert grade["regressions"] >= 1
    assert grade["checks"]["healthy_endpoints"]["passed"] == 999 - grade["regressions"]
