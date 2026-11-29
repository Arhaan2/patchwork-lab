const test = require('node:test');
const assert = require('node:assert/strict');

global.window = global;
require('../site/profile-data.js');
require('../site/profile-policy.js');
const data = PATCHWORK_PROFILE;
const api = ProfileStudy;

test('browser trains in batches, then freezes both held-out scores and recorded decisions', () => {
  const model = api.create();
  while (model.episodes < data.train.length) api.train(model, 37);
  const before = JSON.stringify(model);
  assert.deepEqual(api.test(model), data.published);
  assert.deepEqual(api.replay(model), data.replay);
  const members = data.replay.members;
  assert.deepEqual(members[0].route.slice(0, 6), members[1].route.slice(0, 6));
  assert.notEqual(members[0].route[6], members[1].route[6]);
  assert.deepEqual(members.map(m => m.rule).sort(), ['default', 'profile']);
  assert.equal(JSON.stringify(model), before);
});
