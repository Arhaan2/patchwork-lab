# Patchwork Lab

[Train and test a policy](https://arhaan2.github.io/patchwork-lab/#training) · [Replay a repair](https://arhaan2.github.io/patchwork-lab/#episode) · [EvalSim environment page](https://arhaan2.github.io/evalsim-site/patchwork-lab/)

Patchwork Lab is an offline environment for training and evaluating defensive code-repair agents. Each episode opens with a failed policy check, its input, the observed output, and the expected output. The agent inspects a generated software ownership tree, finds the Python policy function that governs the affected component, and submits corrected source with the records that justify the edit.

The default corpus has 3,000 seeded systems with 1,000 leaf components each and seven or eight levels including the root and leaves. The systems model four types of policy regression through logical components and inherited policy modules.

## Run an episode

For a standalone clone, use uv and CPython 3.12.15. The verified platform is macOS on Apple silicon.

```sh
git clone https://github.com/Arhaan2/patchwork-lab.git
cd patchwork-lab
uv sync --locked --all-groups --no-editable --python 3.12.15
source .venv/bin/activate
patchwork-lab demo --seed 17
```

In seed 17, a request to retain a synthetic record for zero days yields 13 days. Eight inspection records lead to a policy that accidentally uses the cap as a minimum. The reference agent changes `max` to `min`. Its repair passes 178 checks.

In a local checkout, open `site/index.html` in a browser to inspect the recording. Regenerate seed 17 from the project directory with this command.

```sh
patchwork-lab demo --seed 17 --format replay-js > site/replay.js
```

## Train and test in the same environment

Training and scoring both run through `RepairEnv.reset` and `step`. A fixed procedure follows the ownership records to the governing module. A contextual bandit learns which of three edits to submit: set the literal to the declared threshold, use an upper bound, or use a lower bound. Its inputs are the public policy family and whether the source threshold matches the contract. The policy gets one proposed edit per episode. A graded success earns +1 and a rejection earns −0.05.

```sh
patchwork-lab train --policy-seed 17 --output outputs/policy.json
patchwork-lab evaluate --checkpoint outputs/policy.json --cases --output outputs/test.json
patchwork-lab rollout --checkpoint outputs/policy.json --seed 72
```

Training visits the 2,403 training seeds once in manifest order. With probability 0.15 it samples an edit uniformly. Otherwise it chooses the edit with the highest mean observed submission reward for that context. Only the chosen edit receives an update. The validation curve uses 309 separate seeds. The final checkpoint is selected by a fixed training budget. Evaluation freezes the checkpoint and scores the trained policy, its untrained initialization, and the scripted reference on **the same 288 held-out systems**. The untrained policy breaks ties by choosing the first edit, which sets the threshold.

| Frozen policy | Held-out repairs verified |
| --- | ---: |
| Untrained | 146 / 288 |
| Trained | 288 / 288 |
| Scripted reference | 288 / 288 |

All three training seeds (17, 61, 109) produced those test totals. The trained policy solved 142 additional cases with zero paired losses. The paired difference was 49.31 percentage points, with a 95% bootstrap interval of 43.75 to 55.56 for a fixed policy over these test systems. On held-out seed 72, changing the threshold left the faulty 26-day minimum in place. The learned policy changed it to a maximum and passed all 173 grading checks. These scores measure edit selection within the four generated policy families. Evidence collection follows the same fixed procedure throughout.

The full experiment ran on CPU with CPython 3.12.15 on macOS arm64. To reproduce its scorecards and the browser data from a source checkout, run `python -m patchwork_lab.study --check`. The [measured results](benchmarks/learning-v1.json) include validation curves, per-family test scores, paired outcomes, configuration, and split fingerprints.

The browser workbench uses the first 256 training and 64 test systems from those same splits. It fits a new policy in the browser. Its three possible edit outcomes were recorded by running each edit through fresh Python environment instances. During training the browser reveals the reward for the chosen edit. A downloaded browser checkpoint works with the same `evaluate` and `rollout` commands above.

## What varies

| Policy family | Contract checked on synthetic data |
| --- | --- |
| Retention | Cap requested retention at the module’s declared number of days. |
| Review age | A review stays current through its last allowed day, inclusive. |
| Evidence quorum | Require a minimum count of true attestations in a mixed batch. |
| Label redaction | Replace a synthetic label at or above its classification threshold. |

The seed, level count, leaf count, and generator version identify an episode. They control branching, component IDs, local overrides, governing module, contract parameters, mutation and fixtures. Local overrides take precedence over inherited rules. The opening check identifies an affected leaf and keeps its governing module undisclosed. Depth counts levels in the system. The number of inspections needed for an individual repair depends on where the governing module sits.

## Agent interface

Start `patchwork-lab agent --seed 17` for a single episode over standard input and output. It emits an initial JSON object immediately. Send one JSON action per line. Each response contains `observation`, `reward`, `terminated`, `truncated`, and `info`. A pipe client should wait for the response before choosing its next action. End of input closes the session.

| Action | JSON fields | Effect |
| --- | --- | --- |
| `inspect` | `type`, `component` | Read the component, its parent, children, and any declared contract and source. |
| `check` | `type`, `component`, optional `patch` | Run the published fixture. A patch object with `component` and `source` previews a temporary replacement. |
| `submit` | `type`, `component`, `source`, `evidence` | Grade the replacement and the ordered list of inspected component IDs from the reported leaf through the edited module. |

In Python, the same interface is available in-process:

```python
from patchwork_lab.environment import RepairEnv

env = RepairEnv(depth=8, leaves=1000, budget=24)
obs, info = env.reset(seed=17)
action = {"type": "inspect", "component": obs["data"]["component"]}
obs, reward, terminated, truncated, info = env.step(action)
print(obs["data"])
```

Every action consumes one step. Inspections and previews receive −0.01. Invalid actions and rejected submissions receive −0.05. A verified submission receives +1 and terminates the episode. Using the last step without a verified repair truncates it. Reset starts a fresh scenario and clears the evidence record.

### Source and grading

Submit a module containing one `def apply_policy(sample)` function with one return expression. The parser recognizes a small grammar for these policy families, then evaluates its internal representation on fixture data. No submitted Python executes. The editable forms include:

```python
def apply_policy(sample):
    return min(sample["requested_days"], 30)
```

The other families support a threshold comparison on `sample["age_days"]`, a threshold comparison on `sum(sample["attestations"])`, or a conditional `"[withheld]"`/label return based on `sample["classification"]`. The parser also accepts type-appropriate constant returns so the grader can test shortcuts. Syntax variations that normalize to the same supported expression are accepted. Source is limited to 2,048 characters.

A passing preview checks just the reported fixture. The submission grader checks the intervention at all distinct policy boundaries and any newly edited component. Additional fixtures exercise both sides of each threshold, equality, and unrelated valid data. A leaf-only override may clear the reported failure while its governing module still fails. A constant return may pass the public example while breaking neighboring inputs. The tests exercise both cases.

## Corpus and demonstrations

[The checked-in manifest](corpus/episodes-v1.jsonl) contains reconstruction parameters, one system per line. The environment builds its hierarchy on demand. Train, validation and test membership is a stable function of the seed. All three splits use the same four policy families, so a held-out score measures generalization to new configurations within them.

```sh
patchwork-lab manifest --count 3000
patchwork-lab demonstrations --count 3000 > /tmp/patchwork-train.jsonl
patchwork-lab benchmark --count 3000 --split test
```

The [compressed training demonstrations](corpus/train-demos-v1.jsonl.gz) are ready to stream with a gzip reader. Each JSON line contains an episode specification, initial observation, actions, observations, rewards and final outcome. All 16,161 transitions across the 2,403 training seeds reproduced exactly when replayed against fresh environments. The exporter defaults to the training split.

`--count` sets the size of the seed window before filtering. Use `--start` for another window. For a comparison across agents, keep the version, window, split, depth, leaf count, and action budget fixed. Expose observations and the action interface to the policy. The Python package contains the full deterministic generator and reference implementation for reproducibility.

[The reference run](benchmarks/reference-v1.json) verified all 3,000 repairs in 4–10 actions each on CPython 3.12.15 on Apple silicon. The corpus contains 2,403 training seeds, 309 validation seeds, and 288 test seeds. The report records the configuration, manifest hash, outcomes, action counts, and runtime. The scripted policy reads public ownership records and renders the documented contract. Its score measures environment solvability.

## Development

The simulator runs on the Python 3.12 standard library. After the standalone setup above, run the following from the repository root.

```sh
python -I -m pytest -q --import-mode=importlib tests
ruff check .
ruff format --check .
```

The installed console entry point is `patchwork-lab`. The source tree includes the static site, seeded corpus, training demonstrations, reference measurements and tests. Contributors working in the shared RL workspace should use its launcher as described in [AGENTS.md](AGENTS.md).
