# EvalSim Patchwork Lab

Watch the recorded repair of a retention rule that returned 13 days when an export requested zero. Step through the eight ownership records, inspect the changed rule and see the grader’s 178 checks. The visual on the EvalSim homepage and both lab pages uses the same seed 17 recording. [Open the visual replay](https://arhaan2.github.io/patchwork-lab/#repair-visual) · [Browse all Patchwork studies on EvalSim](https://arhaan2.github.io/evalsim-site/patchwork-lab/#studies)

[Code repair at 4,000 endpoints](https://arhaan2.github.io/patchwork-lab/grant-scale.html) · [Learning which exports to test](https://arhaan2.github.io/patchwork-lab/grant-choice.html)

[Finding the unnamed export](https://arhaan2.github.io/patchwork-lab/unnamed-grant.html) · [Replay the group checks and repair](https://arhaan2.github.io/patchwork-lab/unnamed-grant.html#replay)

[Grant repair in a 1,000-endpoint repository](https://arhaan2.github.io/patchwork-lab/grant-source.html) · [Replay the source investigation](https://arhaan2.github.io/patchwork-lab/grant-source.html#replay)

[Governing contracts on 3,000 pairs](https://arhaan2.github.io/patchwork-lab/governing.html#scale-results)

[Filter-writing pilot](https://arhaan2.github.io/patchwork-lab/filter-writing.html#study) · [Replay the partner grant comparison](https://arhaan2.github.io/patchwork-lab/filter-writing.html#replay/grants)

[Tenant isolation pilot](https://arhaan2.github.io/patchwork-lab/tenant-isolation.html#study) · [Replay a tenant export before and after repair](https://arhaan2.github.io/patchwork-lab/tenant-isolation.html#replay)

[Writing the converter patch](https://arhaan2.github.io/patchwork-lab/source-patch.html#study) · [Source-patch replay](https://arhaan2.github.io/patchwork-lab/source-patch.html#replay) · [Which contract applies?](site/governing.html#study) · [Paired contract replay](site/governing.html#replay) · [Direction or scale?](site/factor.html#study) · [Learning the telemetry edit](site/edit.html#study) · [Frozen transfer to telemetry](site/transfer.html#study) · [Two-clue pilot](site/two-clue.html#study) · [Three frozen locators on 3,000 layouts](site/membership-scale.html#study) · [EvalSim environment page](https://arhaan2.github.io/evalsim-site/patchwork-lab/)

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

## How many exports does a repair agent need to run?

Both studies start with the same incident. A nightly export is missing records that an approved partner should receive. Each generated Python repository contains many healthy exports with different access contracts. Once an agent identifies the affected export, it follows its imports and patches the loader or exporter. The grader checks current and revoked grants, owner records, unrelated records and healthy endpoints. The two source-repair agents use their previously published checkpoints and have 24 repair actions.

- **[Learning which exports to test](https://arhaan2.github.io/patchwork-lab/grant-choice.html)** compares three searches at 1,000 endpoints and ten group checks. Full-inventory halving tests half of all remaining routes. Manifest halving first reads the public list of exports that promise partner records. The trained locator uses the same list and learns a group size by trying five split rules on 64 training pairs. A capacity check keeps both possible group outcomes within budget. The frozen locator is evaluated on 64 different pairs.
- **[Code repair at 4,000 endpoints](https://arhaan2.github.io/patchwork-lab/grant-scale.html)** evaluates 64 more pairs. The three searches receive twelve group checks. A fourth control starts with the route named. The search rule selected at 1,000 is used unchanged at 4,000. Each group check executes every selected Python endpoint and returns one mismatch bit.

| Endpoints | Calls per episode, full halving | Calls per episode, manifest halving | Calls per episode, trained locator | Complete pairs repaired per agent and method |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 997.59 | 515.83 | 407.61 | 64 / 64 |
| 4,000 | 3,997.70 | 2,081.41 | 1,655.39 | 64 / 64 |

The chosen rule aims to test a quarter of the remaining eligible exports. At 4,000 endpoints it saved an average of 426 calls per episode over manifest halving and used 11.72 group checks on average, compared with 11.05 for manifest halving. The learned search used fewer calls on 30 pairs, the same number on seven, and more on 27. All 1,792 held-out agent episodes passed across both studies, with zero healthy endpoint regressions. Each replay identifies its selection, either the first different group at 1,000 or the first successful unnamed run at 4,000.

To reproduce the studies from a source checkout, run:

```sh
patchwork-lab grant-choice study --check
patchwork-lab grant-scale study --check
patchwork-lab grant-choice episode --seed 44000 --agent frozen --arm learned
patchwork-lab grant-scale episode --seed 45000 --agent fresh --arm learned
patchwork-lab grant-scale materialize --seed 45000 --member a --output /tmp/patchwork-4000-example
```

The generated repository includes an offline runner and the same export contract manifest used in the experiments. The [1,000-endpoint scorecard](benchmarks/grant-choice-v1.json), [fitted locator](benchmarks/grant-choice-locator.json) and [4,000-endpoint scorecard](benchmarks/grant-scale-v1.json) record the measurements and selection.

## Locate an unnamed export and repair its source

An overnight audit finds approved partner records missing somewhere among 1,000 callable Python exports. The unnamed report contains no route or filename. Each agent starts a separate search with the same sorted route inventory. It tests half the remaining routes at a time. A group check actually runs every selected endpoint and returns one bit indicating whether any output differs from its contract. An owner-only export has a different expected result from a partner-enabled export.

After at most ten group checks, the agent selects one route. Its frozen source-repair policy has a separate 24-action budget to inspect the code and submit a patch. The named control starts with the affected route and receives the same repair budget. Neither condition supplies the faulty file. This experiment uses a fixed halving procedure and the two previously trained repair checkpoints.

Both conditions run on the same 64 fresh pairs, seeds 42000–42063. The paired repositories share the route and incident. One drops the grant in the loader and the other ignores it in the exporter. Each repair is graded on the grant rules and all 999 other endpoints. The scorecard records group checks and the number of endpoint executions they required separately.

Both agents repaired all 64 pairs in both conditions. Each agent identified the affected export in all 128 unnamed episodes, using nine group checks in four episodes and ten in the other 124. Across those 128 searches the audit made 127,708 endpoint calls. Each agent averaged 10.03 source-repair actions in either condition. No healthy endpoint regressed. All 512 held-out episodes passed, so the recording shows the first unnamed success, a loader repair on seed 42000, member A.

```sh
patchwork-lab unnamed-grant episode --seed 42000 --member a --agent frozen --arm unnamed
patchwork-lab unnamed-grant episode --seed 42000 --member a --agent frozen --arm named
patchwork-lab unnamed-grant study --check
```

[Study and replay](https://arhaan2.github.io/patchwork-lab/unnamed-grant.html#replay) · [Paired results](benchmarks/unnamed-grant-v1.json) · [Recorded episode](benchmarks/unnamed-grant-replay.json) · [Run metadata](benchmarks/unnamed-grant-run.json)

## Find a missing grant in a Python repository

The bug report names a nightly export whose approved partner records disappeared. A generated repository has 1,000 callable Python endpoints in 40 route modules, shared services and per-export dependencies. Both members of a pair have the same report, identifiers and call graph. In one, the loader discards current partner grants. In the other, the exporter receives those grants and ignores them. Healthy endpoints include both owner-only and partner-enabled exports.

The level-eight and scale-trained agents each retain their released policy’s preference for matching signatures. A fixed source walker reproduces the report, searches for its route, follows Python imports and reads comparison implementations. On 64 training pairs (40000–40063), each agent tries four combinations of where to look and which sibling return expression to copy. A terminal behavioral grade teaches it which combination to use. The resulting one-file patch runs against generated records. The grader accepts alternative Python predicates in its bounded expression grammar.

Both agents were frozen and tested on 64 new pairs (41000–41063). Two held-out call graphs put adapters between the service and its dependencies. Each agent got the same 24-action budget in both conditions. The only additional information in the hinted condition was the faulty file path. Each grade checks exact target output on four private batches and exercises the other 999 endpoints on one batch.

| Agent | Both members repaired, report only | Both members repaired, file hint | Mean actions, report only / file hint | Healthy endpoint regressions |
| --- | ---: | ---: | ---: | ---: |
| Level-eight | 64 / 64 | 64 / 64 | 10.02 / 5.02 | 0 |
| Scale-trained | 64 / 64 | 64 / 64 | 10.02 / 5.02 | 0 |

All 512 held-out episodes passed. The replay shows the first unhinted success, seed 41000, member A. The study selects the earliest failure if one occurs, in seed, member, agent and hint-condition order. These results measure targeted edits on generated repositories that contain a comparable healthy implementation.

From the root of a source checkout with Patchwork Lab installed, materialize a repository, inspect its endpoints, replay a policy, or reproduce the complete comparison:

```sh
patchwork-lab grant-source materialize --seed 41000 --member a --output /tmp/patchwork-grant-example
python /tmp/patchwork-grant-example/run.py --list
patchwork-lab grant-source episode --seed 41000 --member a --agent frozen
patchwork-lab grant-source episode --seed 41000 --member a --agent fresh --hint
patchwork-lab grant-source study --check
```

[Study and replay](https://arhaan2.github.io/patchwork-lab/grant-source.html#replay) · [All paired results](benchmarks/grant-source-v1.json) · [Recorded source reads and patch](benchmarks/grant-source-replay.json) · [Run metadata](benchmarks/grant-source-run.json)


## Write the tenant filter

Can a patch keep a partner's record only when the target export has an explicit grant? Each pair contains the same export, incident and records. One target manifest grants access to the partner and the other withholds it. The repair scope is the same within each pair. Half the layouts require a shared fix and half a local override. The opening audit contains a requester row and an unrelated row among its records. The grader uses full batches that also include the partner.

The level-eight and scale-trained agents each learned to write `include(owner, requester, grants)` by trying 16 bounded Boolean expressions on 64 training pairs (38000–38063). The only learning signal was the terminal grade. The membership tests use the grants passed to the filter when it runs. The investigators, patch-scope decisions and one-clue locator stayed frozen. The study recorded the existing requester-only filter before training and compared both methods on the same 64 fresh pairs (39000–39063).

| Held-out result for each agent | Supplied filter | Written filter |
| --- | ---: | ---: |
| Pairs with both members repaired | 0 / 64 | 64 / 64 |
| Individual members repaired | 64 / 128 | 128 / 128 |
| Authorized partner rows kept in target exports | 0 / 320 | 320 / 320 |
| Partner rows excluded without a grant | 320 / 320 | 320 / 320 |
| Unrelated rows excluded from target exports | 640 / 640 | 640 / 640 |
| Requester rows kept in target exports | 896 / 896 | 896 / 896 |

Both writers learned `return owner == requester or owner in grants`. Each retained all 3,552 authorized record occurrences across the target and its two consumers and caused zero healthy-consumer regressions. In the first pair, seed 39000, both methods chose the shared binding. System A grants permission for partner record `row-1-3-4a76`. The supplied filter drops it and the written filter keeps it. System B withholds the grant and both filters exclude the same record. The replay shows the submitted source and the native results for both agents.

```sh
python -m patchwork_lab.filter_study --check
python -m patchwork_lab.filter_study --replay
patchwork-lab filter-writing agent --seed 39000 --member a
```

[Study and replay](https://arhaan2.github.io/patchwork-lab/filter-writing.html#replay/grants) · [Per-layout results](benchmarks/filter-writing-v1.json) · [Recorded actions and manifests](benchmarks/filter-writing-replay.json) · [Run metadata](benchmarks/filter-writing-run.json)

## Repair a tenant isolation failure

One of 1,000 synthetic exports returns a row owned by another tenant. A frozen one-clue locator isolates the failing audit. Each investigator then follows eight records, from the audit through the binding and installed policy to an inheriting consumer’s manifest. The paired systems have the same incident and target grant. One inheritor also requires tenant-only exports, so both exports need the shared filter. The other inheritor has an explicit partner grant, so the target needs a local override.

This pilot tests transfer of the released level-eight and scale-trained agents. A domain adapter compares the authorized record IDs for the same batch and supplies the tenant-only filter. Each checkpoint chooses the records and repair binding. Both agents ran without tenant-specific training on the same 64 fresh pairs, seeds 36000–36063, with up to ten group checks per layout and ten repair actions per member.

| Held-out result per agent | Level-eight | Scale-trained |
| --- | ---: | ---: |
| Pairs with both members repaired | 64 / 64 | 64 / 64 |
| Correct shared / local repairs | 64 / 64 of each | 64 / 64 of each |
| Unauthorized record occurrences, before → after | 960 → 0 | 960 → 0 |
| Authorized record occurrences retained | 2,752 / 2,752 | 2,752 / 2,752 |
| Correct consumer citations | 128 / 128 | 128 / 128 |
| Healthy consumer regressions | 0 | 0 |

The grader compares ordered record IDs against independently generated issuance manifests. It runs six batches against the target, the inheriting consumer and an isolated consumer, for 18 comparisons per repair. The batches include mixed owners, own-only, foreign-only and empty inputs. Counts above include each appearance of a row in a graded export. Each repair used eight inspections and one submission.

All held-out repairs passed. In the first pair (36000), the target must exclude `row-1-3-dc86` and retain both rows owned by `tenant-a13e`. System A also excludes that row from its inheriting export after a shared patch. System B’s inheritor is authorized to export it, so a local override preserves that grant. The replay shows both agents, both systems and every graded manifest.

```sh
python -m patchwork_lab.tenant_study --check
python -m patchwork_lab.tenant_study --replay
patchwork-lab tenant-isolation agent --seed 36000 --member b
```

[Study and episode replay](https://arhaan2.github.io/patchwork-lab/tenant-isolation.html#replay) · [Per-layout results](benchmarks/tenant-isolation-v1.json) · [Recorded actions and manifests](benchmarks/tenant-isolation-replay.json) · [Run metadata](benchmarks/tenant-isolation-run.json)

## Write a telemetry converter patch

The level-eight and scale-trained agents each learned to write a replacement `convert(reading)` module. Each writer tried 16 expressions formed from an arithmetic operator, an operand order and either the installed scale or the inspected contract’s scale. The only training signal was the terminal repair reward on 64 training pairs (seeds 32000–32063). Both writers learned to divide the reading by the scale from the governing contract.

Before fitting the writers, the study recorded both frozen numeric-edit agents on 64 fresh pairs (33000–33063). For each member, a source writer follows its numeric counterpart’s investigation and selects its patch destination using the same frozen policy. The one-clue locator has ten group checks among 1,000 exports. Each repair has ten actions including submission. The shared grader evaluates the submitted arithmetic at the selected binding on 12 signed and boundary inputs for each of three streams. Verification also requires the inspected contract citation and the evidence trail.

| Agent | Numeric pairs repaired | Source pairs repaired | Correct citations per method | Healthy consumer regressions per method |
| --- | ---: | ---: | ---: | ---: |
| Level-eight | 64 / 64 | 64 / 64 | 128 / 128 | 0 |
| Scale-trained | 64 / 64 | 64 / 64 | 128 / 128 | 0 |

All four runs passed 4,608 behavioral checks apiece. With no held-out failures, the replay shows the first successful pair, seed 33000. Both members started with a divisor of 100. The source writer emitted `reading // 1000` for A and `reading // 1024` for B. At 1,023 bytes those expressions produce one block and zero blocks respectively. The replay shows the corresponding numeric edits, submitted source and grader verdicts.

Run these commands from the project directory to reproduce the pilot, re-execute the recorded pair, or open a fresh JSON Lines agent session.

```sh
python -m patchwork_lab.source_patch_study --check
python -m patchwork_lab.source_patch_study --replay
patchwork-lab source-patch agent --seed 33000 --member a
```

[Study and episode replay](https://arhaan2.github.io/patchwork-lab/source-patch.html#replay) · [Per-layout results](benchmarks/source-patch-v1.json) · [Recorded actions and grades](benchmarks/source-patch-replay.json) · [Run metadata](benchmarks/source-patch-run.json)

## Trace the governing unit contract

Each pair has the same exports, incident, installed converter, default descriptor and two available contracts. Only the consumer’s active schema changes. One contract defines a block as 1,000 bytes and the other as 1,024. Both fit the reported reading. At 1,023 bytes they require different outputs, one block and zero blocks.

After the one-clue locator selects an export, a repair agent follows eight records to its consumer. The consumer supplies an active schema and two schema-to-contract references. The ninth inspection opens one contract. The tenth action submits the patch with its citation. The grader runs the proposed converter on the export and two consumers, checks the cited record against the agent’s inspection history, and reports behavior separately from citation.

The study records both existing agents on 64 held-out pairs before fitting either agent. Each explores the matching and alternative schema references on 128 separate training pairs. Only the rewards for this choice update the policy. Evaluation uses the same environment with frozen checkpoints. The locator, scope selection and numeric-edit policies carry over from the preceding study.

| Result for each agent on the 64 fresh pairs | Before training | After training |
| --- | ---: | ---: |
| Members citing the governing contract | 0 / 128 | 128 / 128 |
| Members passing every behavioral check | 64 / 128 | 128 / 128 |
| Pairs with both repairs verified | 0 / 64 | 64 / 64 |
| Healthy consumer regressions | 0 | 0 |

Each updated agent passed 4,608 behavioral checks. All 768 member transcripts across both agents and the three earlier suites matched their archived records. The locator found the export on all 64 layouts in 629 group checks, and all 64,000 possible targets fit the ten-check budget.

On layout 26000, both systems reported that 2,552 bytes should yield two blocks. The baseline used the descriptor’s default divisor of 1,024 in both local overrides. Its uncited patch happened to behave correctly for A. On B it returned zero blocks at 1,023 bytes, where B’s contract required one. The fitted agent followed and cited each schema’s contract and used 1,024 for A and 1,000 for B.

```sh
python -m patchwork_lab.governing_study --check
patchwork-lab governing agent --seed 26000 --member a
```

[Study](site/governing.html#study) · [Paired contract split](site/governing.html#replay/split) · [First failed repair](site/governing.html#replay/failure) · [Per-layout results](benchmarks/governing-v1.json) · [Recorded run](benchmarks/governing-run.json)

### Frozen governing agents on 3,000 fresh pairs

This evaluation uses the level-eight and scale-trained agents from release `bb9f023`, including their trained governing-contract decisions. Each receives both members of the same 3,000 pairs (seeds 27000–29999). Both agents follow the same frozen one-clue search among 1,000 exports. The locator has ten group checks per layout. After export selection, each agent has ten repair actions per member, including submission. A pair counts as repaired when both members pass with the correct citation and all behavioral checks.

| Held-out result | Level-eight agent | Scale-trained agent |
| --- | ---: | ---: |
| Correct citations to inspected governing contracts | 6,000 / 6,000 | 6,000 / 6,000 |
| Pairs with both members repaired | 3,000 / 3,000 | 3,000 / 3,000 |
| Behavioral checks passed | 216,000 / 216,000 | 216,000 / 216,000 |
| Healthy consumer regressions | 0 | 0 |

The locator found all 3,000 exports in 29,614 group checks. It used nine checks on 386 layouts and ten on 2,614. A separate traversal of the search trees verified the ten-check bound for all 3,000,000 possible targets. Every repair took nine inspections and one submission. All 12,000 agent episodes passed, so the first-failure replay is empty.

[View the scale results](https://arhaan2.github.io/patchwork-lab/governing.html#scale-results). Reproduce the frozen evaluation from the project directory with `python -m patchwork_lab.governing_scale_study --check`. [Per-layout results](benchmarks/governing-scale-v1.json) · [Run metadata](benchmarks/governing-scale-run.json)

## Decide whether to change the direction or the scale

A telemetry converter can apply the wrong operator or use the wrong numeric factor. A factor edit must supply a positive integer. Each layout has a shared-fix member and a local-override member. The native grader runs the edited converter on the export, an inheriting consumer and a consumer with its own override.

Both released direction-trained agents ran on the 64 fresh mixed pairs (seeds 24000–24063) before training. Each subsequently trained only its edit selection on 128 separate telemetry pairs (23000–23127), using the original one-clue locator and investigation policy. One member of each training pair had a visible contract and the other had a masked contract. The learner tried the existing direction edit and numeric candidates from the installed code, descriptor and reported input/output. It received the terminal behavioral reward for each submission. Evaluation used the same updated checkpoint for visible and masked runs.

| Held-out pairs repaired by each agent | Direction-trained baseline | Updated, contract visible | Updated, contract masked |
| --- | ---: | ---: | ---: |
| Wrong direction | 32 / 32 | 32 / 32 | 32 / 32 |
| Wrong numeric factor | 0 / 32 | 32 / 32 | 16 / 32 |
| All mixed pairs | 32 / 64 | 64 / 64 | 48 / 64 |

All three arms recorded zero regressions in previously healthy consumers. The updated agents each passed the earlier 64 telemetry and 64 retention pairs. Every member transcript and grade on those suites matched the earlier direction-trained checkpoint. The public reference repaired every mixed pair and passed all 3,072 behavioral checks.

The first baseline failure occurred on layout 24000. The converter multiplied 2,236 meters by 60. The contract required multiplication by 100. The baseline flipped the direction, while the visible updated agent installed 100 in a local override. On layout 24001, dividing the reported 2,234 by either 1,000 or 1,024 gave 2 whole units. The masked agent chose 745, another divisor consistent with that reading. On the additional input 1,023 it returned 1 where the contract required 0. The visible agent used the specified 1,024. This comparison measures these learned choices on the generated cases.

Run `python -m patchwork_lab.factor_study --check` from the repository directory to reproduce the training, scores and replays. Interact with the simulator using `patchwork-lab factor agent --seed 24001 --member a`, with optional `--mask-contract`. [Study](site/factor.html#study) · [First failure](site/factor.html#replay/failure) · [First masked failure](site/factor.html#replay/masked) · [Per-layout results](benchmarks/factor-v1.json) · [Run metadata](benchmarks/factor-run.json)

## Learn the telemetry edit and retest retention

The level-eight and scale-trained repair agents each learn how to edit a telemetry converter from native behavioral grades on 128 training pairs (seeds 20000–20127). The fitted parameters cover two source operations, `multiply` and `divide`. Each agent keeps its released checkpoint for investigation, patch scope and retention edits, and uses the same frozen one-clue locator.

The comparison gives each original agent and its updated copy the same 64 fresh telemetry pairs (21000–21063) and 64 fresh retention pairs (22000–22063). Each pair has two consumer contracts. The evaluation records the actual patch, checks for regressions in healthy consumers and compares the retention decisions and grades member by member.

| Pairs fully repaired | Level-eight baseline | Level-eight updated | Scale-trained baseline | Scale-trained updated |
| --- | ---: | ---: | ---: | ---: |
| Telemetry | 0 / 64 | 64 / 64 | 0 / 64 | 64 / 64 |
| Retention | 64 / 64 | 64 / 64 | 64 / 64 | 64 / 64 |

Each updated agent passed 3,072 telemetry and 3,436 retention behavioral checks. All four arms recorded zero regressions in previously healthy consumers. For each agent, all 128 retention transcripts and grades matched its frozen baseline exactly. The locator used 627 group checks on telemetry and 630 on retention.

The first failure belonged to the frozen level-eight baseline on telemetry layout 21000, member A. The faulty export divided 2,012 kilograms by 1,000 and reported 2 grams. Both agents in the replay chose the local override. The baseline stopped without an edit. Its updated counterpart multiplied by 1,000, produced 2,012,000 grams and passed all 24 checks. Both updated agents passed every held-out case.

Run `python -m patchwork_lab.edit_study --check` from the repository directory to reproduce training, evaluation and the replay. The saved edit tables include the training rewards and the fingerprint of the base checkpoint they extend. [Study](site/edit.html#study) · [First-failure replay](site/edit.html#replay) · [Per-layout results](benchmarks/edit-v1.json) · [Level-eight edit table](benchmarks/edit-checkpoints/frozen.json) · [Scale-trained edit table](benchmarks/edit-checkpoints/fresh.json) · [Run metadata](benchmarks/edit-run.json)

## Transfer from retention policies to telemetry conversions

The second codebase converts telemetry readings between units. An export applies its scale factor in the wrong direction. The pilot tests whether the released level-eight and scale-trained repair agents can trace the failed conversion, choose a shared fix or a local override, and correct it before learning from telemetry examples.

The [conversion functions](patchwork_lab/telemetry_stream/converters.py) implement the arithmetic. The [exporter](patchwork_lab/telemetry_stream/exporter.py) applies shared conversions and channel overrides. A failing reading can be traced from the capture through the device, channel, descriptor, pipeline and binding to the conversion source and its inheriting consumer.

Both agents use the same frozen one-clue locator and the same 64 fresh layout pairs (seeds 19000–19063). The locator gets ten group checks among 1,000 exports. The repair agents receive the selected export and investigate members A and B separately. A reference repair through the public interface provides a solvability check for each member.

| Result on the held-out telemetry cases | Level-eight agent | Scale-trained agent | Unit-aware reference |
| --- | ---: | ---: | ---: |
| Complete eight-record investigations | 128 / 128 | 128 / 128 | 128 / 128 |
| Correct shared or local decisions | 128 / 128 | 128 / 128 | 128 / 128 |
| Submitted repairs | 0 | 0 | 128 |
| Pairs fully repaired | 0 / 64 | 0 / 64 | 64 / 64 |

The one-clue locator found all 64 failing exports in 628 group checks. Every possible target met the ten-check bound. The frozen agents' edit tables cover the retention operators `min` and `max`. On telemetry's multiply and divide operators, both stopped before submitting a patch. The reference passed all 3,072 behavioral checks with zero consumer regressions.

The first failure was layout 19000, member A, with the level-eight agent. After nine group checks, the agent traced an export that reported 50,100 meters for a 501-centimeter reading. The contract calls for 5 whole meters. The agent chose the local override and reached the multiply instruction. Its checkpoint had no edit for that instruction. The replay includes the unchanged-code grade and the reference's local division by 100.

Reproduce the pilot from the repository directory with `python -m patchwork_lab.transfer_study --check`. To interact with the first held-out layout over JSON Lines, run `patchwork-lab telemetry agent --seed 19000 --member a`. [Study and replay](site/transfer.html#replay) · [Per-layout results](benchmarks/transfer-v1.json) · [Run metadata](benchmarks/transfer-run.json)

## Allocate the 24 shorter paths using a second clue

The pilot gives the locator a second, fallible report about the same batch. A revision clue can be accompanied by a schedule report, and a schedule clue by a revision report. The locator learns how often that second report appears from 512 separate calibration layouts (seeds 17000–17511). On each calibration layout it discovers the failed export through ordinary group checks. When the second report is absent, the two-clue locator uses the frozen one-clue ordering.

The comparison uses 64 fresh paired layouts (seeds 18000–18063). Both locators see the same manifest, cohorts, primary clue and fault. Only the two-clue locator sees the additional report. Each layout contributes one paired check count. After locating the export, the frozen level-eight and scale-trained repair agents each investigate and repair members A and B. The evaluator also follows both answers to every group check to verify the ten-check budget for every possible target.

| Measured on the 64 held-out pairs | Frozen one-clue locator | Two-clue locator |
| --- | ---: | ---: |
| Total group checks | 632 | 633 |
| Failing exports found in nine checks | 8 | 7 |
| Pairs repaired by each frozen repair agent | 64 / 64 | 64 / 64 |
| Maximum checks over 64,000 possible targets | 10 | 10 |

The second report appeared on eight layouts. It moved the failing export from ten checks to nine once and from nine to ten twice. The other 61 targets kept their depth. Across all 64 pairs, the mean saving was −0.016 checks per layout (paired 95% bootstrap interval −0.078 to +0.031). All 512 member repairs passed with zero consumer regressions.

The first move was a demotion on layout 18008. The failing export `export-8237acf2` was in the revision group and outside the newly flagged schedule group. Exports in both groups moved ahead of it, using up the 24 nine-check paths. Both agents still corrected the threshold for each member, with a local override for A and a shared fix for B.

Reproduce the pilot from the project directory with `python -m patchwork_lab.two_clue_study --check`. [Study](site/two-clue.html#study) · [Replay](site/two-clue.html#replay) · [Per-layout results](benchmarks/two-clue-v1.json) · [Run metadata](benchmarks/two-clue-run.json)

## Three frozen locators on 3,000 fresh layouts

Seeds 14000–16999 are disjoint from the 64-layout clue-guided halving pilot and the earlier 3,000-layout fallback comparison. Each locator sees the same batch clues, has ten group checks and selects one export. Both frozen repair agents then attempt both members of the layout pair. Each layout contributes one observation to the paired cost comparison.

For each locator, the search verifier follows both possible answers to each check until it reaches an individual export. With 1,000 possible targets per layout, this covers nine million locator, layout and export combinations. The actual repairs are graded separately. The predeclared criterion for repeatable savings requires a positive lower bound on the paired 95% interval for mean checks saved by clue-guided halving against fallback, the ten-check bound for every export, and complete repairs with zero consumer regressions.

| Locator | Total group checks | Net checks saved vs fallback | Pairs repaired by each frozen agent | Worst case over 3,000,000 possible targets |
| --- | ---: | ---: | ---: | ---: |
| Clue-guided halving | 29,615 | +255 | 3,000 / 3,000 | 10 checks |
| Budget-aware fallback | 29,870 | 0 | 3,000 / 3,000 | 10 checks |
| Ordinary halving | 29,928 | −58 | 3,000 / 3,000 | 10 checks |

Clue-guided halving met the repeatability criterion. It saved one check on 346 layouts, tied the fallback on 2,563 and spent one extra on 91. Its mean saving was 0.085 checks per layout (paired 95% bootstrap interval 0.0717–0.0980). Ordinary halving tied the fallback on 2,942 layouts and needed one extra check on 58. For each locator, each frozen agent verified all 6,000 member repairs and passed 158,116 behavioral checks with zero consumer regressions.

The first count difference was layout 14000. The schedule clue correctly identified a cohort of 144 containing the failing export, `export-4df938b5`. Only 24 cohort members could receive nine-check paths. The guided assignment moved the target from a nine-check path to a ten-check path. Fallback and ordinary halving each found it in nine. Both agents then corrected the bound in the shared rule for member A and in a local override for member B.

The replay prioritizes the earliest failure anywhere in the run. If every layout passes, it shows the first layout in ascending seed order where any two locators use different numbers of checks. Open the study locally, or reproduce the recorded results with `python -m patchwork_lab.membership_scale_study --check` in a standalone checkout. [Study](site/membership-scale.html#study) · [Replay](site/membership-scale.html#replay) · [Per-layout results](benchmarks/membership-scale-v1.json) · [Run metadata](benchmarks/membership-scale-run.json)

## Choose which exports to put in each half

Exact halving gives 24 of 1,000 exports a nine-check path. The other 976 require ten. Clue-guided halving keeps the same split sizes. At the start of a batch, it assigns exports with the highest frozen clue weights to the shortest paths, breaking weight ties by manifest order. Without a clue it uses the original order. Each check submits the IDs in the chosen half and receives one batch result.

The pilot compares clue-guided halving, the budget-aware fallback and ordinary halving on the same 64 new layouts (seeds 13000–13063). Both frozen repair agents attempt both members after the locator selects an export. The search verifier also considers each of the 1,000 exports as the possible failure, keeping the clue and group memberships fixed. Each branch must end at the correct singleton within ten checks. These counterfactual searches measure the bound. Repairs are graded on the actual failing export.

| Locator | Group checks | Pairs repaired by each frozen agent | Worst case over 64,000 possible targets |
| --- | ---: | ---: | ---: |
| Clue-guided halving | 631 | 64 / 64 | 10 checks |
| Budget-aware fallback | 636 | 64 / 64 | 10 checks |
| Ordinary halving | 638 | 64 / 64 | 10 checks |

Clue-guided halving saved one check against the fallback on eight layouts, tied on 53 and spent one more on three. That is five checks saved in total. The paired 95% bootstrap interval for mean savings was −0.016 to 0.172 checks per layout. The three locators made identical checks on all 24 layouts without a clue. Every agent verified both repairs on every layout with zero consumer regressions.

The first win was layout 13000. A revision clue named a group of 64 exports. Clue-guided halving gave all 24 short paths to exports in that group. The failing export, `export-492ad003`, moved from a ten-check path to a nine-check path. The fallback and ordinary halving each took ten. Both repair agents corrected the bound in the shared rule for member A and in a local override for member B.

Run `python -m patchwork_lab.membership_study --check` from a standalone checkout to reproduce the pilot. In the `patchwork-lab group-choice agent` session, send a `check_group` action with `group` set to `assigned_half`. Its `exports` array must contain distinct IDs for exactly half the current candidates, rounded down. [Study](site/membership.html#study) · [Replay](site/membership.html#replay) · [Per-layout results](benchmarks/membership-v1.json) · [Run metadata](benchmarks/membership-run.json)

## Fallback versus halving on 3,000 fresh layouts

Seeds 10000–12999 are disjoint from both 64-pair pilots, locator fitting and repair-agent training. Each layout has 1,000 exports and one failing retention check. Both locators see the same clues and can spend ten group checks before selecting one export. Each selected export goes to both frozen repair agents. Each agent must verify repairs to both members of the layout pair for it to count as repaired.

Paired savings are the halving count minus the fallback count on the same layout. Each layout contributes once, even though both agents repair two members each. The 95% interval measures uncertainty in mean checks saved per layout by resampling whole layout pairs. The replay gives precedence to the earliest failed layout in either search or repair. When every pair passes, it shows the first layout where checking a clue group safely identifies the export in fewer checks than halving.

| Result | Budget-aware fallback | Halving |
| --- | ---: | ---: |
| Group checks across 3,000 layouts | 29,863 | 29,920 |
| Exports isolated within ten checks | 3,000 / 3,000 | 3,000 / 3,000 |
| Pairs repaired by frozen level-eight agent | 3,000 / 3,000 | 3,000 / 3,000 |
| Pairs repaired by frozen scale-trained agent | 3,000 / 3,000 | 3,000 / 3,000 |

The fallback saved one check on 60 layouts, tied on 2,937 and spent one more on three. The net saving was 57 checks (0.19%), or 0.019 per layout (paired bootstrap 95% interval 0.0140–0.0243). Each agent passed 157,306 behavioral checks under each locator with zero consumer regressions.

On layout 10054 the locators had the same three candidates after eight checks. The fallback checked the one on the changed schedule and found the failing export, `export-dcb53183`. A healthy result would have left two candidates and one check to distinguish them. Halving checked the first candidate in manifest order, which was healthy, then spent its tenth check finding the same export. Both repair agents corrected the bound in the shared rule for member A and in a local override for member B.

Run `python -m patchwork_lab.budget_scale_study --check` from a standalone checkout to reproduce the recorded comparison. [Study](site/budget-scale.html#study) · [Replay](site/budget-scale.html#replay) · [Per-layout results](benchmarks/budget-scale-v1.json) · [Run metadata](benchmarks/budget-scale-run.json)

## Keep both group-check outcomes within budget

The budget-aware locator uses the group-choice pilot's frozen clue weights. Before spending a check, it counts how many exports would remain under each answer. With nine checks remaining after the opening check, either answer may leave at most 512 candidates. The locator takes the best eligible group under the original scoring rule, with halving always available. The same test runs again after each observed result.

The experiment first reruns the original 64 paired layouts (seeds 8000–8063), then compares the frozen rule with halving on 64 fresh pairs (9000–9063). Both locators receive the same clues, legal groups and ten-check budget for 1,000 exports. After selection, the frozen level-eight and scale-trained agents each attempt both members of the pair. A pair counts as repaired only if the agent verifies both repairs.

| Paired layouts | Budget-aware checks | Halving checks | Pairs repaired by each agent with either locator |
| --- | ---: | ---: | ---: |
| Original 64 | 638 | 639 | 64 / 64 |
| Fresh 64 | 633 | 635 | 64 / 64 |

The earlier clue-guided policy missed four exports on the original layouts. The fallback recovered all four. On the fresh layouts it saved one check on each of two layouts and tied halving on the other 62. Each frozen agent verified all 128 member repairs per split with zero consumer regressions under either locator.

On layout 8000 the locator first proposed checking the 96 exports on the recent revision. A healthy result would have left 904 candidates with nine checks left. It rejected the proposal, tested the first 500 exports, observed the failure and kept those 500. The proposal consumed no checks. [Replay the first rejection](site/budget.html#replay) · [Per-layout outcomes](benchmarks/budget-v1.json) · [Execution metadata](benchmarks/budget-run.json)

Open `site/budget.html` locally to explore the scorecard and replay. From the repository root, this command regenerates both and checks their bytes against the recorded run.

```sh
python -m patchwork_lab.budget_study --check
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
