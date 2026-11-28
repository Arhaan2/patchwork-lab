const test = require('node:test');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
global.window = global;
require('../site/revision-data.js');
require('../site/revision-policy.js');
const data = PATCHWORK_REVISION, api = RevisionStudy;

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.keys(value).sort().map(key => [key,canonical(value[key])]));
}

test('browser learns the published frozen checkpoint, test results and full paired recording', () => {
  const model = api.create();
  while (model.episodes < data.train.length) api.train(model,37);
  const digest = createHash('sha256').update(JSON.stringify(canonical(api.checkpoint(model)))).digest('hex');
  assert.equal(digest, data.checkpoint_sha256);
  const before = JSON.stringify(model);
  assert.deepEqual(api.test(model), data.published);
  assert.deepEqual(api.replay(model), data.replay);
  assert.equal(JSON.stringify(model), before);
  assert.equal(data.published.policies.masked_manifest.paired_divergences,0);
  assert.equal(data.published.policies.masked_manifest.full_repairs,data.test.length/2);
});

test('a cold or interrupted run replays its selected records, choices and failed grades', () => {
  for (const n of [0,1,16,128]) {
    const m = api.create();
    api.train(m,n);
    const pair = api.replay(m);
    for (const member of pair.members) {
      const choices = member.trace.slice(0,-1).map(t=>t.action.component);
      const final = member.trace.at(-1);
      assert.deepEqual(final.action.evidence,choices);
      assert.deepEqual(final.observation.data.evidence,choices);
      assert.deepEqual(final.observation.data.first_choices,choices);
      assert.equal(member.success, final.observation.data.passed);
      assert.equal(member.route_correct,final.observation.data.evidence_complete);
    }
    if (!n) {
      assert.equal(pair.divergence.action,null);
      assert.equal(pair.divergence.observation.field,'active_revision');
    }
    const snapshot = api.checkpoint(m);
    snapshot.policy.link[0][0]++;
    assert.notDeepEqual(snapshot.policy,m.policy);
  }
  assert.throws(() => api.train(api.create(),-1),RangeError);
});
