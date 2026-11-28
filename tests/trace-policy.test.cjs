const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const test = require('node:test');
global.window = global;
require('../site/trace-data.js');
require('../site/trace-policy.js');
const data = window.PATCHWORK_TRACE;
const api = window.TraceStudy;

function canonical(v) {
  if (Array.isArray(v)) return v.map(canonical);
  if (v === null || typeof v !== 'object') return v;
  return Object.fromEntries(Object.keys(v).sort().map(k => [k, canonical(v[k])]));
}

test('browser reproduces the frozen Python checkpoint, all scorecards and four transcripts', () => {
  const model = api.create();
  api.train(model, data.train.length);
  const hash = crypto.createHash('sha256').update(JSON.stringify(canonical(api.checkpoint(model)))).digest('hex');
  assert.equal(hash, data.published.checkpoint_sha256);
  assert.deepEqual(api.test(model).policies, data.published.policies);
  assert.deepEqual(api.replay(model), data.replays);
});

test('training survives batching and evaluation leaves RNG and policy unchanged', () => {
  const model = api.create(), whole = api.create();
  const cold = api.test(model).policies.trained;
  assert.equal(cold.all_four, 0);
  assert.equal(cold.unsupported_evidence, cold.episodes);
  assert.ok(api.replay(model).every(item => !item.success));
  while (model.episodes < data.train.length) api.train(model, 37);
  api.train(whole, data.train.length);
  assert.deepEqual(model, whole);
  const before = JSON.stringify(model);
  api.test(model); api.replay(model);
  assert.equal(JSON.stringify(model), before);
  assert.throws(() => api.train(model, -1), RangeError);
});

test('every visitor path selects the exact captured decisions, citations and published grade', () => {
  for (let a=0; a<2; a++) for (let b=0; b<2; b++) for (let plan=0; plan<3; plan++) {
    for (let owner=0; owner<2; owner++) for (let edit=0; edit<2; edit++) {
      const model = api.create();
      for (const [key,row] of Object.entries(model.policy)) {
        const choice = key==='export'? a : key==='configuration'? b : key==='records'? plan :
          key.startsWith('owner:')? owner : edit;
        row[choice] = [1,1];
      }
      for (const episode of api.replay(model)) {
        assert.deepEqual(episode.decisions, [a,b,plan,owner,edit]);
        const final = episode.trace.at(-1);
        assert.deepEqual(final.action.evidence, episode.trace.slice(0,-1).map(t=>t.action.component));
        assert.equal(final.observation.data.passed, episode.success);
        assert.equal(final.observation.data.scope, episode.scope);
        assert.equal(final.action.edit, episode.edit);
        assert.deepEqual(episode.frames.at(-1).record, final);
      }
    }
  }
});
