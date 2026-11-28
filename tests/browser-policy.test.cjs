const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {createSession, trainBatch, freezeAndTest, checkpoint} = require("../site/training.js");

const bundle = {window: {}};
vm.runInNewContext(readFileSync(path.join(__dirname, "../site/training-data.js"), "utf8"), bundle);
const data = bundle.window.PATCHWORK_TRAINING;

test("browser training reproduces the Python policy's first twelve choices", () => {
  const session = createSession(data);
  trainBatch(session, data, 1);
  trainBatch(session, data, 11);
  assert.deepEqual(session.trainActions, [0, 0, 0, 1, 0, 0, 1, 0, 0, 2, 0, 0]);
  assert.equal(session.randomState, 1629392413);
  assert.equal(session.verified, 6);
  assert.deepEqual(session.contexts["label-redaction:same"], {counts: [1, 1, 1], reward_sums: [-5, -5, 100]});
});

test("freezing and inspecting held-out outcomes preserve checkpoint and RNG", () => {
  const session = createSession(data);
  trainBatch(session, data, data.train.length);
  const original = checkpoint(session, data);
  const state = session.randomState;
  const result = freezeAndTest(session, data);
  assert.equal(session.randomState, state);
  assert.deepEqual(checkpoint(session, data), original);
  assert.strictEqual(freezeAndTest(session, data), result);
  assert.equal(result.trained, data.test.filter((trial, i) => trial.outcomes[result.actions[i]].success).length);
  assert.equal(result.untrained, data.test.filter((trial) => trial.outcomes[0].success).length);
  assert.equal(result.reference, data.test.filter((trial) => trial.reference.success).length);
  assert.equal(result.actions.length, data.test.length);
  assert.throws(() => trainBatch(session, data, 1), /frozen/);
  const seen = new Set(data.train.map((trial) => trial.seed));
  assert.ok(data.test.every((trial) => !seen.has(trial.seed)));
});
