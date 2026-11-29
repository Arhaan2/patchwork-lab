const test = require('node:test');
const assert = require('node:assert/strict');
const {snapshot} = require('../site/registry-map.js');

global.window = global;
require('../site/registry-data.js');
require('../site/registry-policy.js');

test('map shows the range change before it shows the selected sources', () => {
  const pair = PATCHWORK_REGISTRY.replay;
  const config = snapshot(pair, 3);
  assert.deepEqual(config.ranges, []);
  assert.equal(config.stops.length, 9);
  assert.ok(config.stops.filter(s => s.frame > 3).every(s => !s.reached && !s.record && !s.handler));
  const registry = snapshot(pair, 5);
  assert.equal(registry.stops.find(s => s.frame === 5).members, 'ab');
  assert.deepEqual(registry.ranges.map(r => [r.schema, r.min, r.max, r.handler]), [
    [6, 1, 6, null], [6, 1, 4, null]
  ]);
  const chosen = snapshot(pair, 6);
  const handlerStops = chosen.stops.filter(s => s.frame === 6);
  assert.deepEqual(handlerStops.map(s => [s.members, s.handler]), [['a', 'preferred'], ['b', 'fallback']]);
  assert.deepEqual(handlerStops.map(s => s.record), pair.members.map(m => m.trace[5].action.component));
  assert.ok(chosen.stops.filter(s => s.frame > 6).every(s => !s.identity && !s.record));
  assert.deepEqual(snapshot(pair, 8).stops.filter(s => s.frame === 8).map(s => s.label), ['Verified', 'Verified']);
});

test('navigation reconstructs the paths and verdicts of each frozen visitor checkpoint', () => {
  for (const episodes of [0, 16, 128]) {
    const model = RegistryStudy.create();
    RegistryStudy.train(model, episodes);
    const pair = RegistryStudy.replay(model);
    const all = snapshot(pair, 8);
    for (const [index, member] of pair.members.entries()) {
      const lane = index ? 'b' : 'a';
      const path = all.stops.filter(s => s.members.includes(lane));
      assert.equal(path.length, 9);
      assert.deepEqual(path.slice(1, 7).map(s => s.record), member.route);
      assert.equal(path[6].handler, member.handler);
      assert.equal(path[7].label.toLowerCase(), member.trace[6].action.edit);
      assert.equal(path[8].label, member.trace[6].observation.data.passed ? 'Verified' : 'Rejected');
      assert.equal(all.ranges[index].handler, member.handler);
    }
    const reached = snapshot(pair, 6).stops.filter(s => s.frame === 6);
    assert.equal(reached.length, pair.members[0].route[5] === pair.members[1].route[5] ? 1 : 2);
    assert.equal(snapshot(pair, 0).stops.filter(s => s.reached).length, 1);
  }
});
