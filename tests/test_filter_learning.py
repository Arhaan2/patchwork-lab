"""Identify which decision the filter writer learned and which paths were frozen."""

from pathlib import Path

import pytest

from patchwork_lab import filter_learning as learn
from patchwork_lab import membership_policy, tenant_policy
from patchwork_lab.filter_env import FilterEnv
from patchwork_lab.filter_program import FilterProgram
from patchwork_lab.scale_study import digest
from patchwork_lab.transfer_study import frozen_inputs

ROOT = Path(__file__).resolve().parents[1]


def opened(locator, seed, member):
    env = FilterEnv()
    initial, _ = env.reset(seed, member=member)
    search = membership_policy.locate(env, initial, locator)
    return env, search["selection"]["observation"]


def test_grammar_writes_executable_predicates_using_runtime_grants():
    installed = "def include(owner, requester, grants):\n    return True\n"
    programs = [FilterProgram.parse(learn.write_source(installed, e)) for e in learn.EXPRESSIONS]
    assert len({p.source for p in programs}) == len(learn.EXPRESSIONS) == 16
    assert all(p.error is None for p in programs)
    for owner in ("delta", "acme"):
        winners = [
            p
            for p in programs
            if all(
                p.predicate((row, owner, grants)) == (row == owner or row in grants)
                for row in (owner, "alpha", "beta", "gamma")
                for grants in ((), ("alpha",), ("beta", "gamma"))
            )
        ]
        assert len(winners) == 1
    with pytest.raises(ValueError, match="Unknown filter expression"):
        learn.write_source(installed, "owner == 'company-id'")


@pytest.mark.parametrize("agent", ("frozen", "fresh"))
def test_writer_retains_supplied_investigation_and_uses_source_rewards(agent, monkeypatch):
    locator, models, _ = frozen_inputs(ROOT)
    model = models[agent]
    frozen = digest([model, locator])
    supplied = {}
    for member in ("a", "b"):
        env, report = opened(locator, 40018, member)
        supplied[member] = tenant_policy.repair(env, report, model)

    # The baseline's edit method cannot provide a source answer to the writer.
    def forbidden_supplied_edit(self):
        raise AssertionError("Writer invoked the supplied tenant-only edit.")

    monkeypatch.setattr(tenant_policy.TenantInvestigator, "select_edit", forbidden_supplied_edit)
    writer = learn.fit(model, locator, learn.TRAIN[:16])
    assert all(row[0] == 2 for row in writer["scores"].values())
    assert writer["training"]["episodes"] == 2 * len(learn.EXPRESSIONS)
    assert writer["scores"]["owner == requester or owner in grants"] == [2, 2]
    saved = digest(writer)
    programs = []
    for member in ("a", "b"):
        env, report = opened(locator, 40018, member)
        run = learn.repair(env, report, model, writer)
        control = supplied[member]
        assert run["trace"][:-1] == control["trace"][:-1]
        submit, base = run["trace"][-1]["action"], control["trace"][-1]["action"]
        assert all(submit[k] == base[k] for k in ("component", "evidence", "citation"))
        assert submit["edit"] == "source" and "source" not in base
        assert run["success"] and run["grade"]["scope_correct"]
        assert run["grade"]["foreign_after"] == 0
        assert run["grade"]["authorized_retained"] == run["grade"]["authorized_expected"]
        programs.append(submit["source"])
    # A single general filter responds to a changed grant without embedding any layout IDs.
    assert programs[0] == programs[1]
    assert sum(r["success"] for r in supplied.values()) == 1
    assert digest([model, locator]) == frozen and digest(writer) == saved


def test_winning_source_follows_native_terminal_rewards(monkeypatch):
    locator, models, _ = frozen_inputs(ROOT)
    model = models["frozen"]
    seeds = learn.TRAIN[:16]
    ordinary = learn.fit(model, locator, seeds)

    class InvertedRewards(FilterEnv):
        def step(self, action):
            obs, reward, done, truncated, info = super().step(action)
            return obs, -reward if action["type"] == "submit" else reward, done, truncated, info

    monkeypatch.setattr(learn, "FilterEnv", InvertedRewards)
    inverted = learn.fit(model, locator, seeds)
    assert inverted["scores"] == {k: [n, -r] for k, (n, r) in ordinary["scores"].items()}
    runs = []
    for writer in (ordinary, inverted):
        env, report = opened(locator, 40019, "a")
        runs.append(learn.repair(env, report, model, writer))
    assert runs[0]["success"] and not runs[1]["success"]
    assert runs[0]["trace"][-1]["action"]["source"] != runs[1]["trace"][-1]["action"]["source"]
    with pytest.raises(ValueError, match="training split"):
        learn.fit(model, locator, [39000])
    with pytest.raises(ValueError, match="fitted to this frozen checkpoint"):
        learn.repair(env, report, models["fresh"], ordinary)
