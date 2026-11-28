const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const test = require('node:test');
global.window = global;
require('../site/scope-data.js');
require('../site/scope-policy.js');
const data = window.PATCHWORK_SCOPE;
const { create, train, checkpoint, test: score } = window.ScopeStudy;

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (value === null || typeof value !== 'object') return value;
  return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]));
}

test('Python and browser produce the same complete checkpoint and held-out totals', () => {
  const model = create();
  train(model, data.train.length);
  const serialized = JSON.stringify(canonical(checkpoint(model)));
  const digest = crypto.createHash('sha256').update(serialized).digest('hex');
  assert.equal(digest, data.published.checkpoint_sha256);
  assert.deepEqual(score(model).policies, data.published.policies);
  assert.deepEqual(window.ScopeStudy.replay(model), data.replays);
  assert.deepEqual(data.replays.map(r => r.trace.at(-1).observation.data.scope), ['shared', 'local']);
});

test('freezing does not update the policy and training is invariant to batch size', () => {
  const one = create(), batch = create();
  const earlyReplay = window.ScopeStudy.replay(one);
  assert.equal(earlyReplay[0].frames.length, 2);
  assert.deepEqual(earlyReplay.map((r) => r.success), [true, false]);
  assert.equal(score(one).policies.trained.both_repaired, 0);
  for (let step = 0; step < data.train.length; step += 17) train(one, 17);
  train(batch, data.train.length + 1);
  assert.deepEqual(one, batch);
  const before = JSON.stringify(one);
  score(one);
  assert.equal(JSON.stringify(one), before);
  assert.throws(() => train(one, -1), RangeError);
});

test('all sixteen featured replay paths agree with fresh Python environment runs', () => {
  for (let probe = 0; probe < data.probes.length; probe++) {
    for (let edit = 0; edit < data.scopes.length; edit++) {
      const model = create();
      model.trained.probe[probe] = [1, 1];
      for (const context of data.contexts) model.trained[context][edit] = [1, 1];
      window.ScopeStudy.replay(model).forEach((episode, member) => {
        const trace = episode.trace.map(t => ({ ...t, reward: Math.round(100 * t.reward) }));
        const digest = crypto.createHash('sha256').update(JSON.stringify(canonical(trace))).digest('hex');
        assert.equal(digest, data.replay_options[member].trace_hashes[probe][edit]);
      });
    }
  }
});
