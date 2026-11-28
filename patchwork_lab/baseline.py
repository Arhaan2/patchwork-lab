"""Reference repair policy and deterministic episode transcripts."""

from __future__ import annotations

from .environment import JsonObject, RepairEnv
from .scenarios import reference_source


class ReferencePolicy:
    """Walk ownership records and render the documented policy contract."""

    def __init__(self) -> None:
        self._lineage: list[str] = []
        self._patch: JsonObject = {}

    def act(self, observation: JsonObject) -> JsonObject | None:
        event, data = observation["event"], observation["data"]
        if event == "report":
            self._lineage = []
            self._patch = {}
            return {"type": "inspect", "component": data["component"]}
        if event == "inspection":
            self._lineage.append(data["component"])
            if data["source"] is None:
                return {"type": "inspect", "component": data["parent"]}
            contract = data["contract"]
            self._patch = {
                "component": data["component"],
                "source": reference_source(contract["family"], contract["parameter"]),
            }
            return {"type": "check", "component": self._lineage[0], "patch": self._patch.copy()}
        if event == "check" and data["passed"]:
            return {"type": "submit", **self._patch, "evidence": list(self._lineage)}
        return None


def run_baseline(env: RepairEnv, seed: int, *, collect_trace: bool = True) -> JsonObject:
    """Run a policy through reset/step only; retain its public trace on request."""
    policy = ReferencePolicy()
    initial, initial_info = env.reset(seed)
    observation, info = initial, initial_info
    trace: list[JsonObject] = []
    terminated = truncated = False
    total = 0.0
    while not (terminated or truncated):
        action = policy.act(observation)
        if action is None:
            break
        observation, reward, terminated, truncated, info = env.step(action)
        total += reward
        if collect_trace:
            trace.append(
                {
                    "action": action,
                    "observation": observation,
                    "reward": reward,
                    "terminated": terminated,
                    "truncated": truncated,
                    "info": info,
                }
            )
    return {
        "seed": seed,
        "initial": initial,
        "initial_info": initial_info,
        "success": info["success"],
        "steps": info["steps"],
        "total_reward": round(total, 6),
        "terminated": terminated,
        "truncated": truncated,
        "trace": trace,
    }
