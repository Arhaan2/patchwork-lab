"""Train and freeze a record-ranking policy in the paired retention-repair simulator."""

from __future__ import annotations

import hashlib
from collections import Counter
from functools import lru_cache
from itertools import batched

from .corpus import json_line, specifications
from .learning import PolicyRng
from .revision_env import BUDGET, MEMBERS, RevisionEnv, layout_signature

FORMAT = "patchwork-revision-policy-v1"
DEFAULT_LAYOUTS = 1000
SEEDS = (17, 61, 109)
WARMUP = 128
EPSILON = 0.20
SCOPES = ("shared", "local")
EDITS = ("threshold", "bound")
MODES = ("trained", "untrained", "masked_manifest", "wrong_route", "reference")
ROWS = ("link", "owner:same", "owner:different", "edit:min", "edit:max")


@lru_cache(maxsize=32)
def cases(layouts, split):
    if type(layouts) is not int or not 1 <= layouts <= 100000:
        raise ValueError("layouts must be in 1..100000")
    episodes = []
    for spec in specifications(count=layouts, split=split):
        seed = spec["seed"]
        members = sorted(
            MEMBERS, key=lambda m: hashlib.sha256(f"revisions/{seed}/{m}".encode()).digest()
        )
        episodes.extend((seed, m) for m in members)
    return tuple(episodes)


def empty(rows=ROWS):
    return {key: [[0, 0], [0, 0]] for key in rows}


def mean(cell):
    return cell[1] / cell[0] if cell[0] else 0


class Investigator:
    """Only public observations enter these decisions. Grades arrive after submission."""

    def __init__(self, table, mode, rng=None, episodes=0):
        self.table = table
        self.mode = mode
        self.rng = rng
        self.epsilon = 1 if episodes < WARMUP else EPSILON
        self.decisions = []
        # Explore coherent link preferences across an episode. Without this,
        # five independent random reads seldom reach a gradeable repair.
        self.preference = None
        if rng and rng.random() < self.epsilon:
            self.preference = int(rng.random() * 2)

    def select(self, record):
        links = record["links"]
        masked = self.mode == "masked_manifest" and record["kind"] == "manifest"
        features = [int(not masked and link["key"] == record["selector"]) for link in links]
        reverse = self.mode == "wrong_route" and record["kind"] == "manifest"
        return self.rank("link", features, reverse)

    def rank(self, row, features, reverse=False):
        if self.mode == "reference":
            scores = features
        elif reverse:
            scores = [1 - feature for feature in features]
        elif self.preference is not None:
            scores = [int(f == self.preference) for f in features]
        else:
            scores = [mean(self.table[row][f]) for f in features]
        index = max(range(len(features)), key=scores.__getitem__)
        self.decisions.append((row, features[index]))
        return index

    def choose(self, key, reference):
        if self.mode == "reference":
            index = reference
        elif self.rng and self.rng.random() < self.epsilon:
            index = int(self.rng.random() * 2)
        else:
            index = max(range(2), key=lambda i: mean(self.table[key][i]))
        self.decisions.append((key, index))
        return index

    def patch(self, report, binding, source):
        same = report["expected"] == binding["sibling_expected"]
        owner = self.choose("owner:" + ("same" if same else "different"), int(not same))
        edit = self.choose("edit:" + source["operation"], int(source["operation"] == "max"))
        return SCOPES[owner], EDITS[edit]

    def describe(self, record, component):
        return {
            "selector_name": record["selector_name"],
            "selector": record["selector"],
            "candidates": record["links"],
            "component": component,
        }

    def diagnostics(self, grade):
        return {}

    def credit(self, reward):
        for key, index in self.decisions:
            cell = self.table[key][index]
            cell[0] += 1
            cell[1] += reward


def run(seed, member, table, *, mode="trained", rng=None, episodes=0, trace=False):
    check_mode(seed, mode, rng, MODES)
    return rollout(RevisionEnv(), Investigator(table, mode, rng, episodes), seed, member, trace)


def check_mode(seed, mode, rng, modes):
    if mode not in modes:
        raise ValueError("unknown investigator mode")
    if rng and (mode != "trained" or next(specifications(start=seed, count=1))["split"] != "train"):
        raise ValueError("policy updates require a training layout")


def rollout(env, policy, seed, member, trace, *, initial=None):
    """Run a repair from reset or continue from an existing episode's opening report."""
    if initial is None:
        initial, _ = env.reset(seed, member=member)
    report = record = initial["data"]
    binding = None
    evidence, transitions = [], []
    while record["links"]:
        index = policy.select(record)
        component = record["links"][index]["component"]
        action = {"type": "inspect", "component": component}
        obs, reward, terminated, truncated, info = env.step(action)
        evidence.append(component)
        if trace:
            transitions.append(
                dict(
                    action=action,
                    observation=obs,
                    reward=reward,
                    terminated=terminated,
                    truncated=truncated,
                    info=info,
                    decision={
                        "level": len(evidence),
                        **policy.describe(record, component),
                    },
                )
            )
        record = obs["data"]
        if "candidates" in record:
            binding = record
    scope, edit = policy.patch(report, binding, record)
    action = {
        "type": "submit",
        "component": binding["candidates"][scope],
        "edit": edit,
        "evidence": evidence,
    }
    obs, reward, terminated, truncated, info = env.step(action)
    grade = obs["data"]
    if policy.rng:
        policy.credit(round(reward))
    # Evaluation labels are computed after decisions have been committed.
    repair_class = "-".join(
        (
            scope if grade["scope_correct"] else SCOPES[1 - SCOPES.index(scope)],
            edit if grade["edit_correct"] else EDITS[1 - EDITS.index(edit)],
        )
    )
    result = dict(
        seed=seed,
        member=member,
        route=evidence,
        scope=scope,
        edit=edit,
        success=grade["passed"],
        route_correct=grade["evidence_complete"],
        owner_correct=grade["scope_correct"],
        edit_correct=grade["edit_correct"],
        repair_class=repair_class,
        first_choice_correct=grade["first_choice_correct"],
        sibling_regressions=grade["sibling_regressions"],
        **policy.diagnostics(grade),
    )
    if trace:
        transitions.append(
            dict(
                action=action,
                observation=obs,
                reward=reward,
                terminated=terminated,
                truncated=truncated,
                info=info,
                decision={"scope": scope, "edit": edit},
            )
        )
        result.update(initial=initial, trace=transitions)
    return result


def config(policy_seed, layouts, *, budget=BUDGET):
    return dict(
        layouts=layouts,
        policy_seed=policy_seed,
        budget=budget,
        warmup=WARMUP,
        epsilon=EPSILON,
        train_episodes=len(cases(layouts, "train")),
        held_out_layouts=len(cases(layouts, "test")) // len(MEMBERS),
    )


def fit(*, policy_seed=17, layouts=DEFAULT_LAYOUTS, episodes=None):
    return train_pairs(run, FORMAT, ROWS, config(policy_seed, layouts), episodes)


def train_pairs(roll, checkpoint_format, rows, settings, episodes):
    layouts = settings["layouts"]
    training = cases(layouts, "train")
    if not training or not cases(layouts, "test"):
        raise ValueError("a training and a test layout are required")
    if episodes is None:
        episodes = len(training)
    if type(episodes) is not int or not 0 <= episodes <= len(training):
        raise ValueError("episodes must select a prefix of the training split")
    table, rng = empty(rows), PolicyRng(settings["policy_seed"])
    for seen, (seed, member) in enumerate(training[:episodes]):
        roll(seed, member, table, rng=rng, episodes=seen)
    return dict(
        format=checkpoint_format,
        config=settings,
        training=dict(episodes=episodes, layouts=(episodes + 1) // 2, split="train"),
        policy=table,
    )


def validate(model):
    validate_pairs(model, FORMAT, config, ROWS, {"link": 5, "owner": 1, "edit": 1})


def validate_pairs(model, checkpoint_format, settings, rows, decisions_per_episode):
    try:
        cfg, training, policy = model["config"], model["training"], model["policy"]
        PolicyRng(cfg["policy_seed"])
        if model["format"] != checkpoint_format or cfg != settings(
            cfg["policy_seed"], cfg["layouts"]
        ):
            raise ValueError("incompatible revision checkpoint")
        seen = training["episodes"]
        if (
            type(seen) is not int
            or not 0 <= seen <= cfg["train_episodes"]
            or training != {"episodes": seen, "layouts": (seen + 1) // 2, "split": "train"}
        ):
            raise ValueError("invalid training prefix")
        if set(policy) != set(rows):
            raise ValueError("invalid policy rows")
        totals = Counter()
        for key in rows:
            row = policy[key]
            if not isinstance(row, list) or len(row) != 2:
                raise ValueError("invalid policy row")
            for cell in row:
                if (
                    not isinstance(cell, list)
                    or len(cell) != 2
                    or any(type(x) is not int for x in cell)
                ):
                    raise ValueError("invalid policy cell")
                count, reward = cell
                if count < 0 or abs(reward) > count or (count + reward) % 2:
                    raise ValueError("invalid policy credit")
                totals[key.split(":")[0]] += count
        if totals != {key: seen * n for key, n in decisions_per_episode.items()}:
            raise ValueError("invalid decision counts")
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("invalid revision checkpoint") from exc


def summarize(results, levels=5):
    pairs = list(batched(results, 2))
    if any(
        len(pair) != 2
        or pair[0]["seed"] != pair[1]["seed"]
        or {r["member"] for r in pair} != set(MEMBERS)
        for pair in pairs
    ):
        raise ValueError("scoring requires both revisions of each layout")
    classes = {s + "-" + e: {"episodes": 0, "full_repairs": 0} for s in SCOPES for e in EDITS}
    members = {m: {"episodes": 0, "full_repairs": 0} for m in MEMBERS}
    for item in results:
        for bucket in (classes[item["repair_class"]], members[item["member"]]):
            bucket["episodes"] += 1
            bucket["full_repairs"] += item["success"]
    return dict(
        layouts=len(pairs),
        episodes=len(results),
        full_repairs=sum(r["success"] for r in results),
        both_repaired=sum(a["success"] and b["success"] for a, b in pairs),
        paired_divergences=sum(a["route"] != b["route"] for a, b in pairs),
        both_routes_correct=sum(a["route_correct"] and b["route_correct"] for a, b in pairs),
        **{
            k: sum(r[k] for r in results)
            for k in ("route_correct", "owner_correct", "edit_correct", "sibling_regressions")
        },
        patch_correct=sum(r["owner_correct"] and r["edit_correct"] for r in results),
        first_choice_correct=[
            sum(r["first_choice_correct"][i] for r in results) for i in range(levels)
        ],
        per_class=classes,
        per_member=members,
    )


def evaluate(model, *, include_cases=False, split="test"):
    validate(model)
    return score_pairs(model, split, include_cases, MODES, ROWS, run, summarize, layout_signature)


def score_pairs(model, split, include_cases, modes, rows, rollout_case, summarize_cases, signature):
    if split not in ("test", "validation"):
        raise ValueError("frozen scoring requires validation or test layouts")
    episodes = cases(model["config"]["layouts"], split)
    if not episodes:
        raise ValueError("empty evaluation split")
    result = dict(
        split=split,
        manifest_sha256=hashlib.sha256(json_line(episodes).encode()).hexdigest(),
        policy_seed=model["config"]["policy_seed"],
        training_episodes=model["training"]["episodes"],
        layout_signatures=sorted(set(tuple(signature(s)) for s, _ in episodes)),
        policies={},
    )
    # Run controls together while the same generated layout is in memory.
    tables = {mode: empty(rows) if mode == "untrained" else model["policy"] for mode in modes}
    outcomes = {mode: [] for mode in modes}
    for seed, member in episodes:
        for mode in modes:
            outcomes[mode].append(rollout_case(seed, member, tables[mode], mode=mode))
    for mode in modes:
        result["policies"][mode] = summarize_cases(outcomes[mode])
        if include_cases:
            result.setdefault("cases", {})[mode] = outcomes[mode]
    result["summary"] = result["policies"]["trained"]
    return result


def divergences(members):
    first, second = members
    observation = action = None
    observations = [[m["initial"], *(t["observation"] for t in m["trace"][:-1])] for m in members]
    for level, (a, b) in enumerate(zip(*observations, strict=True)):
        if a == b:
            continue
        ad, bd = a["data"], b["data"]
        field = next((k for k in ("selector", "component", *ad) if ad.get(k) != bd.get(k)), None)
        if field is not None:
            observation = {
                "level": level,
                "field": ad["selector_name"] if field == "selector" else field,
                "key": field,
                "values": [ad.get(field), bd.get(field)],
            }
        break
    for level, (ta, tb) in enumerate(zip(first["trace"], second["trace"], strict=True), 1):
        if ta["action"] != tb["action"]:
            action = {
                "level": level,
                "values": [ta["action"]["component"], tb["action"]["component"]],
            }
            break
    return {"observation": observation, "action": action}


def replay(model, seed):
    validate(model)
    members = [run(seed, m, model["policy"], trace=True) for m in MEMBERS]
    return {
        "schema": "patchwork-revision-replay-v1",
        "seed": seed,
        "members": members,
        "divergence": divergences(members),
    }
