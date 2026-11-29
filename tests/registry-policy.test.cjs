const test = require('node:test');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
global.window = global;
require('../site/registry-data.js');
require('../site/registry-policy.js');
const api = RegistryStudy, data = PATCHWORK_REGISTRY;

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.keys(value).sort().map(k => [k, canonical(value[k])]));
}

test('the offline workbench trains the same frozen policy as the live simulator', () => {
  const model = api.create();
  while (model.episodes < data.train.length) api.train(model, 37);
  const before = JSON.stringify(model);
  const digest = createHash('sha256').update(JSON.stringify(canonical(api.checkpoint(model)))).digest('hex');
  assert.equal(digest, data.checkpoint_sha256);
  assert.deepEqual(api.test(model), data.published);
  assert.deepEqual(api.replay(model), data.replay);
  assert.equal(JSON.stringify(model), before);
  assert.deepEqual(data.replay.members.map(m => m.handler).sort(), ['fallback', 'preferred']);
});
