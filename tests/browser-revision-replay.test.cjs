const test = require("node:test");
const assert = require("node:assert/strict");
const {compare} = require("../site/revision-ui.js");

global.window = global;
require("../site/revision-data.js");
require("../site/revision-policy.js");

test("the active manifest changes before the first different record selection", () => {
  const pair = PATCHWORK_REVISION.replay;
  const {paths, evidence, first} = compare(pair);
  assert.equal(evidence, pair.divergence.observation.level);
  assert.equal(first, pair.divergence.action.level);
  assert.equal(paths[0][evidence].selected, paths[1][evidence].selected);
  assert.deepEqual(paths.map(path => path[first].selector), pair.divergence.observation.values);
  assert.deepEqual(paths.map(path => path[first].selected), pair.divergence.action.values);
  for (const [member, path] of paths.entries()) {
    const raw = pair.members[member];
    const picks = path.filter(frame => frame.kind === "inspect");
    assert.equal(picks.length, 5);
    picks.forEach((frame, i) => {
      const seen = i ? raw.trace[i - 1].observation : raw.initial;
      assert.deepEqual(frame.choices.map(({key, component}) => ({key, component})), seen.data.links);
      assert.equal(frame.choices.find(link => link.chosen).component, raw.trace[i].action.component);
    });
    const grade = raw.trace.at(-1).observation.data;
    assert.equal(path.at(-2).raw.decision.scope, grade.scope);
    assert.equal(path.at(-2).raw.decision.edit, grade.edit);
    assert.deepEqual(path.at(-2).code.map(([, value]) => value), [
      raw.trace.at(-2).observation.data.source, grade.source_before, grade.source_after
    ]);
    assert.equal(path.at(-1).text, grade.passed ? "Repair verified" : "Repair rejected");
  }
});

test("the untrained replay reports identical record selections and actual grader outcomes", () => {
  const pair = RevisionStudy.replay(RevisionStudy.create());
  const {paths, first} = compare(pair);
  assert.equal(first, -1);
  assert.deepEqual(paths[0].filter(f => f.kind === "inspect").map(f => f.selected),
    paths[1].filter(f => f.kind === "inspect").map(f => f.selected));
  for (const [i, path] of paths.entries()) {
    const grade = pair.members[i].trace.at(-1).observation.data;
    const rows = Object.fromEntries(path.at(-1).rows);
    assert.equal(rows["First wrong level"], grade.first_wrong_level ?? "None");
    assert.equal(rows["Evidence chain"], grade.evidence_complete ? "Complete" : "Incomplete");
    assert.equal(path.at(-1).text, grade.passed ? "Repair verified" : "Repair rejected");
  }
});
