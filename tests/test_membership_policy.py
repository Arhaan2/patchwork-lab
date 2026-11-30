"""Exercise leaf assignment and the public, explicitly enumerated half-check action."""

import io
import json

from patchwork_lab import group_choice_study as groups
from patchwork_lab import membership_policy as policy
from patchwork_lab.__main__ import cli
from patchwork_lab.group_choice_env import GroupChoiceEnv


def slot_depth(size, target):
    left, right, count = 0, size, 0
    while right - left > 1:
        middle = (left + right) // 2
        if target < middle:
            right = middle
        else:
            left = middle
        count += 1
    return count


def test_weights_assign_shortest_depths_first_with_stable_manifest_ties():
    opening, _ = GroupChoiceEnv().reset(8000)
    batch = opening["data"]
    checkpoint = groups.fit_locator()
    weights = groups.export_weights(batch, checkpoint)
    order = policy.ordered_exports(batch, checkpoint)
    assert set(order) == set(batch["exports"]) and len(set(order)) == len(order) == 1000
    depths = [slot_depth(len(order), i) for i in range(len(order))]
    assert sorted(depths) == [9] * 24 + [10] * 976
    assert tuple(depths) == policy.slot_depths(len(order))
    assigned = [order[i] for i in sorted(range(len(order)), key=depths.__getitem__)]
    assert assigned == sorted(batch["exports"], key=weights.__getitem__, reverse=True)
    assert max(weights.values()) > min(weights.values())
    neutral = {**batch, "clue": {"signal": "none"}}
    assert policy.ordered_exports(neutral, {}) == batch["exports"]


def test_only_exact_unique_surviving_halves_can_be_tested():
    env = GroupChoiceEnv()
    manifest = env.reset(8000)[0]["data"]["exports"]
    for ids in (
        [],
        None,
        manifest[:499],
        manifest[:501],
        [manifest[0]] * 500,
        [*manifest[:499], {}],
        [*manifest[:499], "unknown"],
    ):
        env.reset(8000)
        invalid, _, done, trunc, info = env.step(
            {"type": "check_group", "group": "assigned_half", "exports": ids}
        )
        assert invalid["event"] == "error" and not done and not trunc and info["group_checks"] == 1
        valid = env.step(
            {"type": "check_group", "group": "assigned_half", "exports": manifest[::2]}
        )[0]
        assert valid["event"] == "group_check" and valid["remaining"] == 8
        candidates = valid["data"]["candidates"]
        removed = next(e for e in manifest if e not in candidates)
        stale = [*candidates[:249], removed]
        invalid = env.step({"type": "check_group", "group": "assigned_half", "exports": stale})[0]
        assert invalid["event"] == "error"
        assert invalid["remaining"] == 7
    env.reset(8000)
    wrong_fields = env.step({"type": "check_group", "group": "half", "exports": manifest[:500]})[0]
    assert wrong_fields["data"]["message"] == "Expected fields group, type."


def test_session_replays_actual_memberships_and_selection(monkeypatch, capsys):
    seed = 8000
    env = GroupChoiceEnv()
    opening, _ = env.reset(seed)
    run = policy.locate(env, opening, groups.fit_locator())
    assert run["located"] and run["remaining"] == [run["export"]]
    assert any(step["action"]["group"] == "assigned_half" for step in run["checks"])
    events = [*run["checks"], run["selection"]]
    for step in run["checks"]:
        tested = set(step["tested"])
        assert len(tested) == len(step["before"]) // 2
        failed = run["export"] in tested
        assert step["observation"]["data"]["failed"] == failed
        assert step["retained"] == [e for e in step["before"] if (e in tested) == failed]
    actions = "".join(json.dumps(s["action"]) + "\n" for s in events)
    monkeypatch.setattr("sys.stdin", io.StringIO(actions))
    assert cli(["group-choice", "agent", "--seed", str(seed), "--member", "b"]) == 0
    initial, *responses = map(json.loads, capsys.readouterr().out.splitlines())
    assert initial["observation"] == opening
    for response, step in zip(responses, events, strict=True):
        if step is not run["selection"]:
            assert response == {k: step[k] for k in response}
    assert responses[-1]["observation"]["data"]["component"] == run["export"]
