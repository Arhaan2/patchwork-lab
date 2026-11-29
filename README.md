# Patchwork Lab

[Compare clue-guided checks with halving](https://arhaan2.github.io/patchwork-lab/group-choice.html#study) · [Replay the first different check](https://arhaan2.github.io/patchwork-lab/group-choice.html#replay) · [Original localization pilot](https://arhaan2.github.io/patchwork-lab/localization.html#study) · [EvalSim environment page](https://arhaan2.github.io/evalsim-site/patchwork-lab/)

Patchwork Lab is an offline environment for training and evaluating defensive code-repair agents. Each episode opens with a failed policy check, its input, the observed output, and the expected output. The agent inspects a generated software ownership tree, finds the Python policy function that governs the affected component, and submits corrected source with the records that justify the edit.

The original edit-selection study has 3,000 seeded systems with 1,000 leaf components each and seven or eight levels including the root and leaves. Later studies train the investigator to choose where to patch, select an edit, and follow an active revision through five records. The six-level study adds a handler registry. At level seven the agent resolves the governing rule from the export profile. At level eight it follows that rule to a consumer whose contract determines where the repair belongs. All studies run locally on CPU.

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

## Choose a group using batch clues

Both locators start from the same failed retention batch and the same manifest of 1,000 exports. A batch can mention a recent revision, a schedule change, or neither. The report includes the IDs of the exports on that revision and on that schedule. When the report mentions a change, the generator places the fault in the named group with probability 0.8. An unrelated change and a misleading report are both possible.

At each step the locators can test half of the remaining exports or the survivors belonging to either named group. A group check returns whether it reproduced the failure. The candidate list narrows to the tested group or its complement. A locator has ten checks and one export selection. Correct selection opens the eight-level repair with a fresh ten-action budget. A healthy selection ends the episode.

Locator fitting uses seeds 7000–7063. The paired evaluation uses 64 new layouts, seeds 8000–8063. Both locators receive the same clue, group memberships and legal actions, and their selected exports go through the same level-eight and scale-trained repair checkpoints. [Study and results](https://arhaan2.github.io/patchwork-lab/group-choice.html#study) · [Experiment record](benchmarks/group-choice-v1.json)

On training batches the revision clue's group reproduced the fault 15 of 21 times and the schedule clue's group did so 19 of 22 times. The locator adds one hit and one miss per clue to estimate reliability. At each check it scores the available groups by estimated checks remaining plus ten times the probability of a missed export, assuming it halves after that check. It recalculates the scores after observing the result. If the budget expires with multiple candidates, it selects the highest-weight survivor, breaking ties by manifest order. Halving always isolates one export within this budget.

| Held-out result | Clue-guided | Halving |
| --- | ---: | ---: |
| Group checks across all 64 layouts | 567 | 639 |
| Checks per layout | 8.86 | 9.98 |
| Correct exports | 60 / 64 | 64 / 64 |
| End-to-end pairs repaired by each checkpoint | 60 / 64 | 64 / 64 |
| Episodes repaired once the export was located, per checkpoint | 120 / 120 | 128 / 128 |

All 32 relevant clues reduced the search cost. The locators tied on all 25 batches without a clue. In the seven batches with misleading clues, the trained locator reached its budget with multiple candidates and selected the correct export three times. Removing the clues reproduced the halving score of 639 checks and 64 correct exports.

The first divergence was the opening check on layout 8000. A recent revision covered 96 exports. The trained locator checked those 96, while halving checked the first 500. Both checks reproduced the failure. The two searches isolated the same export in eight and ten checks, respectively. Layout 8017 contains the first missed export. [Replay the first divergence](https://arhaan2.github.io/patchwork-lab/group-choice.html#replay) · [Replay the first miss](https://arhaan2.github.io/patchwork-lab/group-choice.html#first-miss)

```sh
python -m patchwork_lab.group_choice_study --check
patchwork-lab group-choice agent --seed 8000 --member a
```

In the JSON Lines session, read `data.options` to see the groups available. Send `{"type":"check_group","group":"half"}` to check the first half of the current candidates, or use an offered `revision` or `schedule` group. Use `select_export` to commit to a manifest ID, then `inspect` and `submit` for the repair.

## Locate one failing export among 1,000

The batch report gives the requested retention, the expected and actual outputs for one failure, and an ordered list of 1,000 opaque export IDs. The locator can test a range of that list. Each group check returns one bit indicating whether any export in the range produced the wrong output. A single export selection ends the search. Selecting the failing export opens its real eight-record repair episode with ten repair actions available. Selecting a healthy export ends the episode immediately.

The locator always tests the first half of its remaining candidates. Training determines which half to keep after a passing or failing check. It evaluates all four possible response rules on the same 64 training layouts (seeds 5000–5063) and selects by the reward for the final export selection. The winning rule keeps the tested interval when it fails and the complement when it passes. Every repair policy receives the same locator actions on both members of each test pair.

The 64 held-out layouts (seeds 4000–4063) are separate from locator fitting and from the two repair checkpoints' earlier training. The locator found all 64 exports, four in nine checks and 60 in ten. The original level-eight checkpoint and the scale-trained checkpoint each repaired 128/128 episodes and 64/64 pairs. Each passed 3,515 behavioral probes with zero consumer regressions. In the control where the failing export was named from the start, each also repaired 128/128 episodes.

No held-out episode failed. In the recorded first test pair, layout 4000, the locator selected the 54th export. Both agents traced the same reversed bound. In A the consumer needed 51 days, so they installed a local 19-day override. In B the consumer also needed 19 days, so they corrected the shared rule. [Held-out replay](https://arhaan2.github.io/patchwork-lab/localization.html#replay) · [Scorecard and per-layout outcomes](benchmarks/localization-v1.json)

The first failure **during training** occurred on seed 5000. The candidate rule kept the first 500 exports after their check passed, discarding the half that contained the fault. Its eventual selection retained exactly the required 50 days. The environment rejected that selection and ended the episode before repair. [Replay the first training miss](https://arhaan2.github.io/patchwork-lab/localization.html#training-failure)

```sh
python -m patchwork_lab.localization_study --check
patchwork-lab localization agent --seed 4000 --member a
```

In the JSON Lines session, send `{"type":"check_group","start":0,"stop":500}` to test the first 500 exports. Range offsets start at zero and exclude the stop offset. Send `{"type":"select_export","component":"<manifest ID>"}` to commit to one export. A correct selection returns the usual failed-export report. Continue with the public `inspect` and `submit` actions. To regenerate the result and capture local run metadata, run `python -m patchwork_lab.localization_study --metadata outputs/localization-run.json` from the repository root after creating the `outputs` directory.

## Eight-level repair across 3,000 layouts

Each layout contains exactly 1,000 distinct terminal consumer contracts reachable by following public inspection links. The opening report names an additional failing export. A layout produces two episodes with the same IDs, source, and inspection path. Only the inheriting consumer's required retention differs. Each agent has ten actions to follow eight records, cite them in order, choose the patch destination, and correct the threshold or bound. The grader exercises the target and every registered consumer of the active rule on boundary inputs.

The pilot used 24 separate seeds (3000–3023). A traversal through the public interface reached 37,764 records, including all 24,000 endpoints. The reference policy repaired both members of every pair. Reusing their verified citations, the grader rejected all 144 alternative scope/edit combinations.

The corpus uses 2,000 training layouts (seeds 0–1999), 500 validation layouts (2000–2499), and 500 test layouts (2500–2999). Each split has its own set of tree shapes. The frozen policy matches the original published level-eight checkpoint from training seed 17. A second investigator starts with an empty policy table and trains once on the 4,000 scaled training episodes using the same observations, actions, exploration schedule and reward. Both checkpoints freeze before validation and test.

| Checkpoint | Validation pairs repaired | Test pairs repaired | Test checks passed | Healthy consumers regressed |
| --- | ---: | ---: | ---: | ---: |
| Frozen level eight | 500 / 500 | 500 / 500 | 25,838 / 25,838 | 0 |
| Freshly trained | 500 / 500 | 500 / 500 | 25,838 / 25,838 | 0 |

Both agents completed every test episode in nine actions. Test layout 2500 shows why the same source edit needs two different destinations. System A’s inheriting consumer shares the export’s 13-day cap, so both agents fixed the shared rule. System B’s consumer still requires 38 days, so both agents corrected the bound in a local override. The test measures transfer of learned choices between tree shapes with the same record fields and a known failing export.

The experiment selects the first failed test episode by ascending layout seed, then agent (frozen first), then member (A first). If only validation has a failure, it records that split's first failure. If both agents pass all held-out episodes, it records test layout 2500. The replay includes both policies and both members.

```sh
python -m patchwork_lab.scale_study pilot
python -m patchwork_lab.scale_study run --checkpoints outputs/scale
python -m patchwork_lab.scale_study --check
patchwork-lab scale agent --seed 2500 --member a
```

Run these commands from the repository root after the standalone setup above. The second command regenerates the scorecard and browser recording and saves the two policies. The third independently regenerates the study and checks the published files byte for byte. [Experiment record](benchmarks/scale-v1.json) · [Execution metadata](benchmarks/scale-run.json)

## Choose the patch scope at level eight

Two exports report the same retention failure. The investigator follows the manifest, revision, configuration, binding, registry and handler to the same rule in both systems. At that seventh record it reads the implementation and the list of other consumers. Exactly one inherits this rule. The agent must identify that consumer and open its contract for the eighth inspection.

If the consumer also requires the shorter retention period, a shared fix repairs both components. If the consumer requires the original period, the target needs a local override. The pair differs only in the consumer’s required output. The faulty source, route and candidate patch destinations are identical. The replay shows the changed expectation at inspection eight, then the chosen destination at submission.

The agent has ten actions to inspect the records, choose a shared or local destination, and submit a threshold or bound correction with its eight ordered citations. The grader applies the selected edit and checks the target and every listed consumer. Evaluation scores the first consumer inspected, patch scope, source edit and complete repairs separately. In the browser, train a checkpoint in batches, freeze it and replay its choices on the featured held-out pair.

The contextual bandit receives comparisons computed from the records it opens. These include whether each consumer uses this rule and whether the inspected contract agrees with the target. It learns how to act on those comparisons from the terminal repair reward. For each of three CPU training seeds (17, 61 and 109), the policy trained on 801 pairs, then passed all 113 validation pairs and all 86 held-out pairs with frozen weights. The held-out split covers both handlers and both rule sources, each with all four combinations of scope and edit. [Experiment record](benchmarks/consumer-v1.json)

| Frozen investigator, training seed 17 | Correct consumer | Correct scope | Verified repairs | Both repaired | Healthy consumers regressed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trained | 172 / 172 | 172 / 172 | 172 / 172 | 86 / 86 | 0 |
| Consumer expectation hidden | 172 / 172 | 86 / 172 | 86 / 172 | 0 / 86 | 86 |
| Rule relationship hidden | 72 / 172 | 122 / 172 | 72 / 172 | 36 / 86 | 21 |
| Always patch shared | 172 / 172 | 86 / 172 | 86 / 172 | 0 / 86 | 86 |
| Always patch locally | 172 / 172 | 86 / 172 | 86 / 172 | 0 / 86 | 0 |

In held-out layout 27, both runs find the same reversed bound. For a 73-day request, System A’s inheriting consumer requires 67 days. The investigator installs a 22-day override for the target. System B’s consumer also requires 22 days, so the investigator fixes the shared rule. A local patch in B would leave that consumer broken. [Jump to the patch decision](https://arhaan2.github.io/patchwork-lab/consumer.html#divergence)

```sh
patchwork-lab consumer train --policy-seed 17 --output outputs/consumer-policy.json
patchwork-lab consumer evaluate --checkpoint outputs/consumer-policy.json --cases --output outputs/consumer-test.json
patchwork-lab consumer replay --checkpoint outputs/consumer-policy.json --seed 27 --output outputs/consumer-replay.json
patchwork-lab consumer agent --seed 27 --member a
python -m patchwork_lab.consumer_study --check
```

## Resolve the retention rule at level seven

Both members of a pair start with the same failure and follow the same manifest, revision, configuration, binding, registry and handler. The manifest names the export profile. At the handler a single field differs between the two systems. If the active profile declares `retention`, the agent should open that profile’s rule. If it declares only `compression`, the agent should open the handler default. Another profile also declares retention, so finding that word alone is insufficient.

The seventh inspection opens the rule’s source code. The agent chooses the shared owner or a local override from the sibling contract, corrects the threshold or bound, and submits seven ordered citations. A nine-action budget allows one extra inspection. The grader runs the target and sibling checks. A pair earns a pass only when both episodes succeed.

The investigator is a contextual bandit. Its inputs include an exact field lookup computed from the manifest and handler records it opened. From the terminal reward it learns which rule to open for each lookup outcome, which earlier records to follow, and which repair to submit. Training and frozen evaluation use the same environment. The browser workbench lets visitors train in batches, freeze at any point, inspect the held-out scorecard and replay the choices their checkpoint made.

On CPU, each of three training seeds (17, 61 and 109) saw 801 training pairs, then passed all 113 validation pairs and all 86 held-out test pairs with frozen weights. The test covered both handlers, both rule sources and all four repairs. Sixteen ordered field tables appeared under different active profiles that required opposite rule choices. [Experiment record](benchmarks/profile-v1.json)

| Frozen investigator, training seed 17 | Correct first rule inspection | Verified repairs | Both members repaired |
| --- | ---: | ---: | ---: |
| Trained | 172 / 172 | 172 / 172 | 86 / 86 |
| Before training | 0 / 172 | 0 / 172 | 0 / 86 |
| Export profile hidden | 86 / 172 | 86 / 172 | 0 / 86 |
| Handler fields hidden | 86 / 172 | 86 / 172 | 0 / 86 |
| Always use handler default | 86 / 172 | 86 / 172 | 0 / 86 |

In held-out layout 27, both runs reach the fallback handler with the `archive` profile. System A declares `archive.retention`, so the agent opens the archive rule and corrects its bound. System B declares `archive.compression`, so it opens the handler default and corrects its threshold. Both repairs preserve the healthy siblings. [Jump to the two rule choices](https://arhaan2.github.io/patchwork-lab/profile.html#divergence)

```sh
patchwork-lab profile train --policy-seed 17 --output outputs/profile-policy.json
patchwork-lab profile evaluate --checkpoint outputs/profile-policy.json --cases --output outputs/profile-test.json
patchwork-lab profile replay --checkpoint outputs/profile-policy.json --seed 27 --output outputs/profile-replay.json
patchwork-lab profile agent --seed 27 --member a
python -m patchwork_lab.profile_study --check
```

## Resolve the handler at level six

Two exports report the same retention failure. They ran the same exporter revision with the same schema. The agent follows the run manifest, exporter revision, configuration and policy binding to a registry that lists two source records. The preferred handler runs when the schema from the configuration falls within its supported range, including either endpoint. Otherwise the fallback runs.

Change one endpoint in that registry and the effective source changes. At the fifth inspection the agent sees the changed range. At the sixth it chooses a handler record. It must still determine whether the repair belongs on a shared policy or a local override, correct the threshold or bound, and cite the six active records in order. There are eight actions available, allowing an extra inspection before submission.

```sh
patchwork-lab registry train --policy-seed 17 --output outputs/registry-policy.json
patchwork-lab registry evaluate --checkpoint outputs/registry-policy.json --cases --output outputs/registry-test.json
patchwork-lab registry replay --checkpoint outputs/registry-policy.json --seed 27 --output outputs/registry-replay.json
patchwork-lab registry agent --seed 27 --member a
```

Use member `b` to open the paired case over JSON Lines. Use `train --episodes 16` to reproduce a partially trained browser checkpoint. From a source checkout, `python -m patchwork_lab.registry_study --check` reproduces the experiment and browser data.

The investigator remembers the schema from the configuration it read. Its handler policy gets a feature indicating whether that schema lies inside the observed inclusive range. It learns which handler to open for each feature value from the final repair reward. The record choices leading to the registry, repair destination and edit also receive that reward.

Layout seeds 0–999 supply 801 training pairs, 113 validation pairs and 86 held-out test pairs. Test routes have three three-way record choices, a branching pattern held out of training. Both handlers occur once per test pair, and each leads to all four repair classes across the test set. Sixteen registry ranges recur with different schemas that resolve to opposite handlers. Training seeds 17, 61 and 109 each verified both members of all 86 test pairs with zero healthy sibling regressions on CPU. [Experiment record](benchmarks/registry-v1.json)

| Frozen investigator, training seed 17 | Correct handler source | Verified repairs | Pairs with both repairs |
| --- | ---: | ---: | ---: |
| Trained | 172 / 172 | 172 / 172 | 86 / 86 |
| Before training | 1 / 172 | 1 / 172 | 0 / 86 |
| Remembered schema hidden | 86 / 172 | 86 / 172 | 0 / 86 |
| Registry range hidden | 86 / 172 | 86 / 172 | 0 / 86 |
| Always open the preferred handler | 86 / 172 | 86 / 172 | 0 / 86 |

In held-out layout 27, both exports use schema v6. System A's registry supports v1–v6, so the agent opens the preferred handler and corrects its numeric threshold. System B's registry supports v1–v4, so the agent opens the fallback and corrects its bound. Play the investigation map to follow both episodes, or select a record to inspect that step. After freezing your own investigator, the map follows its choices, including a shared path when both episodes open the same source. [See the handler choice on the map](https://arhaan2.github.io/patchwork-lab/registry.html#divergence)

## Follow the active revision through five records

Two exports report the same retention failure. Their records use the same IDs and contain the same candidate revisions, including the archived policy. Only the run manifest's active-revision value changes. An agent that makes the same choices in both episodes can reach plausible source code in both and still repair the wrong revision.

| Record inspected | Evidence available for the next decision |
| --- | --- |
| 1. Run manifest | Which exporter revision processed this run |
| 2. Exporter revision | Which configuration applies to this revision |
| 3. Effective configuration | Which binding governs this export |
| 4. Policy binding | Which source to read and what a sibling's contract requires |
| 5. Governing source | Whether to correct the numeric threshold or the bound operation |

The opening report supplies the reference for finding the run manifest. The investigator selects each inspection by record ID. It then chooses a shared repair or a local override, chooses the edit and submits the evidence it gathered. The seven-action budget allows one extra inspection beyond the five records and the submission. The grader checks the evidence chain, the target's behavior and the effect on siblings.

```sh
patchwork-lab revision train --policy-seed 17 --output outputs/revision-policy.json
patchwork-lab revision evaluate --checkpoint outputs/revision-policy.json --cases --output outputs/revision-test.json
patchwork-lab revision replay --checkpoint outputs/revision-policy.json --seed 27 --output outputs/revision-replay.json
patchwork-lab revision agent --seed 27 --member a
```

Use `--member b` to investigate the paired case over JSON Lines. Training and evaluation use the same observation and action interface. Run `python -m patchwork_lab.revision_study --check` to reproduce the published experiment and browser assets.

At each level the investigator can see whether a candidate's key matches the selector on the current record. It learns how to rank candidates with that feature, where to patch and which edit to make from the submission reward. The published policy follows one path through the records. An external agent can use the spare inspection to backtrack.

Every pair stays together in its split. Among layout seeds 0–999, training uses 801 layouts (1,602 episodes) with zero or one three-way choice per route. Validation uses 113 layouts with two three-way choices. The 86 held-out test layouts each have three. Each case still presents the same kinds of records and the same two possible edits. All three training seeds (17, 61 and 109) repaired both members of every held-out pair on CPU. [Experiment record](benchmarks/revision-v1.json)

| Frozen investigator, training seed 17 | Cases with a complete active route | Cases with a verified repair | Pairs with both repairs |
| --- | ---: | ---: | ---: |
| Trained | 172 / 172 | 172 / 172 | 86 / 86 |
| Before training | 1 / 172 | 1 / 172 | 0 / 86 |
| Active revision hidden from the trained investigator | 86 / 172 | 86 / 172 | 0 / 86 |
| Trained investigator forced onto the inactive revision | 0 / 172 | 0 / 172 | 0 / 86 |

In held-out layout 27, both exports retain data for 67 days against a 22-day cap. The first difference appears when the investigator opens the same manifest. Its active-revision field changes, and at the second inspection the investigator selects a different exporter record. One path leads to a shared threshold of 67 that should be 22. The other leads to a local function that applies `max` where it needs `min`. [Compare the two recorded paths](https://arhaan2.github.io/patchwork-lab/revision.html#divergence)

## Trace and repair all four cases

Each layout generates four systems with the same opening retention failure. A shared module or a local override can be at fault. In either location, a cap can fail because the threshold is too high or because the function treats the cap as a minimum. The reported fixture alone cannot distinguish those possibilities.

The investigator follows the export's configuration to the policy binding. A sibling's contract supplies evidence about ownership. The effective source supplies evidence about the edit. Submitting a repair requires choosing the destination and the change and citing the records inspected. The grader checks behavior at the target and across its siblings. A layout counts as solved only if **all four repairs** pass with supporting evidence.

```sh
patchwork-lab trace train --policy-seed 17 --output outputs/trace-policy.json
patchwork-lab trace evaluate --checkpoint outputs/trace-policy.json --cases --output outputs/trace-test.json
patchwork-lab trace replay --checkpoint outputs/trace-policy.json --seed 27 --output outputs/trace-replay.json
```

An external agent can use the same budget and observation interface over JSON Lines. The caller selects the case at launch. The agent receives the opening report and learns about the case by inspecting the records it references.

```sh
patchwork-lab trace agent --seed 27 --member shared-threshold
```

The supported members are `shared-threshold`, `shared-bound`, `local-threshold`, and `local-bound`. Both training and testing use `TraceEnv.reset` and `step`. The five-action budget allows four inspections and one edit. One learned policy decides whether to spend inspections on the archive or audit records, which records to inspect at the binding, which owner to change, and which source transformation to apply. Following the selected references and collecting their IDs for the submission are deterministic. A threshold edit replaces the numeric cap. A bound edit changes the aggregation to `min`, preserving the literal. Every inspected record has a cost, and the submission reward comes from the evidence and behavioral grader.

All four cases for a layout stay in one split. The study trains once through 801 layouts (3,204 episodes), validates on 113, and tests on 86. The three exploration seeds (17, 61 and 109) gave the same held-out scores on CPU using CPython 3.12.15 on Apple silicon. The evidence controls freeze the trained policy and mask just one cue at decision time. An incorrect owner and an incorrect edit are counted separately and can occur in the same episode. [Experiment record](benchmarks/trace-v1.json)

| Frozen policy | Layouts with all four repaired | Individual cases verified | Wrong owner | Wrong edit | Healthy sibling regressions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trained | 86 / 86 | 344 / 344 | 0 | 0 | 0 / 1,364 |
| Untrained | 0 / 86 | 0 / 344 | 172 | 172 | 476 / 1,364 |
| Sibling evidence masked | 0 / 86 | 172 / 344 | 172 | 0 | 476 / 1,364 |
| Source evidence masked | 0 / 86 | 172 / 344 | 0 | 172 | 0 / 1,364 |
| Scripted reference | 86 / 86 | 344 / 344 | 0 | 0 | 0 / 1,364 |

In held-out layout 27, every export reports 67 days against a 22-day cap. The sibling's own 22- or 67-day contract distinguishes a shared fix from a local one. Reading `min(requested_days, 67)` points to the wrong literal. Reading `max(requested_days, 22)` points to the wrong operator. The replay shows the inspected records, selected destination, source before and after, and the grader's sibling checks.

The browser can freeze before training, after a batch, or after all 3,204 episodes. Replay that checkpoint from the scorecard or download it for Python. To reproduce a partial run from scratch, pass its episode count to `trace train --episodes`. To reproduce the published scores and browser assets from the repository root, run `python -m patchwork_lab.trace_study --check`.

## Investigate a shared policy or a local override

Two cases open with the same retention failure, the same component IDs and the same available edits. A patch to the shared owner changes the cap for all descendants that inherit its policy. An override changes the cap for the reported component alone. A sibling's contract tells the investigator which change preserves the policy for the other components. Siblings with their own overrides keep their caps.

Train the investigator, freeze its checkpoint and compare both decisions on a layout. The replay contains the observations that were available at each action and the grader's verdict.

```sh
patchwork-lab scope train --policy-seed 17 --output outputs/scope-policy.json
patchwork-lab scope evaluate --checkpoint outputs/scope-policy.json --cases --output outputs/scope-test.json
patchwork-lab scope replay --checkpoint outputs/scope-policy.json --seed 27 --output outputs/scope-replay.json
```

An external agent can interact with either member over JSON Lines. The caller selects the member at launch. The agent receives the same opening report for both. The two-action budget allows one optional inspection before the agent submits its source edit. It can inspect the shared source, a sibling with its own override, or a sibling inheriting the shared policy. Each inspection costs 0.01 reward. Submitting an edit ends the episode and earns +1 for a verified repair or −1 for a failed one.

```sh
patchwork-lab scope agent --seed 27 --member shared
patchwork-lab scope agent --seed 27 --member local
```

Training and testing use the same `ScopeEnv.reset` and `step`. The learner chooses which record to read, then where to apply the retention cap. The source expression is supplied. Training credits the inspection with the total episode reward and credits the edit with its submission reward. Evaluation freezes both decisions. The evidence-masked comparison runs the same training procedure but hides the inspected record from the edit decision.

The primary metric counts a pair only when **both** repairs pass the target and every sibling check. Both members of every layout stay in one split. The CPU experiment uses 801 training pairs, 113 validation pairs and 86 held-out test pairs. Each of three training runs with different exploration seeds (17, 61 and 109) produced the following test counts. [Paired scorecard](benchmarks/scope-v1.json)

| Policy | Pairs with both repairs | Individual repairs | Previously healthy siblings regressed |
| --- | ---: | ---: | ---: |
| Trained investigator | 86 / 86 | 172 / 172 | 0 / 685 |
| Trained with sibling evidence masked | 0 / 86 | 86 / 172 | 233 / 685 |
| Always repair the shared rule | 0 / 86 | 86 / 172 | 233 / 685 |
| Scripted reference | 86 / 86 | 172 / 172 | 0 / 685 |

In held-out layout 27, both reports show 48 days against a 29-day cap. One inheriting sibling's contract says 29 days, so the investigator repairs the shared rule. In the paired case the same sibling's contract says 48 days, so the investigator leaves that rule in place and installs a local override. All seven siblings pass in each case. [Step through both decisions](https://arhaan2.github.io/patchwork-lab/#scope-replay)

The browser trains on the rewards of the chosen actions using transitions generated by the Python simulator. Freeze at any point, including before training, and choose **Replay my investigator** on the scorecard to see how that checkpoint handles layout 27. Its downloadable checkpoint works with the same `scope evaluate` and `scope replay` commands. To reproduce the published runs, replay and browser transitions from the repository root, run `python -m patchwork_lab.scope_study --check`.

## Train and test in the same environment

In the original edit-selection study, training and scoring both run through `RepairEnv.reset` and `step`. A fixed procedure follows the ownership records to the governing module. A contextual bandit learns which of three edits to submit using the public policy family and whether the source threshold matches the contract. Its options are to set the literal to the declared threshold, use an upper bound, or use a lower bound. The policy gets one proposed edit per episode. A graded success earns +1 and a rejection earns −0.05.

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
