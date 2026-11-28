const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {describeFrame} = require("../site/scope.js");

const bundle = {window: {}};
vm.runInNewContext(readFileSync(path.join(__dirname, "../site/scope-data.js"), "utf8"), bundle);
const cases = bundle.window.PATCHWORK_SCOPE.replays;

test("both recordings open on identical evidence and reveal the inspected sibling contract", () => {
  const openings = cases.map((episode) => describeFrame(episode, 0));
  assert.deepEqual(openings[0], openings[1]);
  const inspected = cases.map((episode) => describeFrame(episode, 1));
  for (const frame of inspected) {
    assert.ok(frame.title.includes(String(frame.observation.expected)));
    assert.ok(frame.detail.includes(String(frame.observation.actual)));
  }
  assert.notEqual(inspected[0].title, inspected[1].title);
});

test("the decision shows the actual edit scope, decisive evidence and recorded verdict", () => {
  for (const episode of cases) {
    const decision = describeFrame(episode, episode.frames.length - 1);
    const evidence = episode.trace.find((step) => step.observation.data.kind === "inherited").observation.data;
    assert.equal(decision.title, episode.scope === "shared" ? "Fix the shared policy" : "Add a local override");
    assert.ok(decision.detail.includes(evidence.expected + "-day"));
    assert.equal(decision.observation.scope, episode.scope);
    assert.deepEqual(decision.record, episode.trace.at(-1));
    assert.ok(decision.observation.target_passed);
    assert.equal(decision.observation.siblings_passed, decision.observation.siblings);
  }
});
