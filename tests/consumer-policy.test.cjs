const test = require('node:test');
const assert = require('node:assert/strict');
global.window = global;
require('../site/consumer-data.js');
require('../site/consumer-policy.js');

test('training in batches freezes the published patch fork and consumer outcomes', () => {
  const api = ConsumerStudy, data = PATCHWORK_CONSUMER, model = api.create();
  for (let i = 0; model.episodes < data.train.length; i++) api.train(model, i % 2 ? 128 : 17);
  const before = JSON.stringify(model);
  assert.deepEqual(api.test(model), data.published);
  const recording = api.replay(model);
  assert.deepEqual(recording, data.replay);
  const [a,b] = recording.members;
  assert.deepEqual(a.route, b.route);
  assert.notEqual(a.scope, b.scope);
  assert.equal(a.edit, b.edit);
  assert.equal(JSON.stringify(model), before);
});
