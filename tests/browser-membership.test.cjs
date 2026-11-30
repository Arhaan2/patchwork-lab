const test = require('node:test');
const assert = require('node:assert/strict');
require('../site/membership-data.js');
const {scores, config, replay} = global.PATCHWORK_MEMBERSHIP;
const {arms, depthRows, eventsFor, headline} = require('../site/membership.js');
const reader = require('../site/locator-reader.js');

test('the three-arm table uses the actual search budgets and both frozen repair grades', () => {
  const rows = reader.measures(scores, arms);
  for (const [index, arm] of Object.keys(arms).entries()) {
    const actual = scores.locators[arm];
    assert.equal(rows[0][index + 1], actual.checks.toLocaleString('en-US'));
    for (const [offset, agent] of ['frozen', 'fresh'].entries()) {
      assert.equal(rows[3 + offset][index + 1], reader.ratio(actual.repairs[agent].pairs, scores.layouts));
      assert.equal(rows[5 + offset][index + 1], reader.num(actual.repairs[agent].regressions));
    }
  }
  const pair = scores.paired.guided_vs_guarded;
  assert.equal(pair.total_saved, scores.locators.guarded.checks - scores.locators.guided.checks);
  assert.equal(pair.fewer + pair.equal + pair.more, scores.layouts);
  assert.match(headline({total_saved: -1}), /1 more check/);
  assert.match(headline({total_saved: 0}), /same total/);
});

test('the certificate displays every export and the entire depth distribution for each locator', () => {
  const {depths, rows} = depthRows(scores.bound);
  for (const [index, arm] of Object.keys(arms).entries()) {
    const cert = scores.bound[arm];
    assert.equal(cert.exports_verified, config.exports_per_layout * scores.layouts);
    assert.deepEqual(rows[index], [arms[arm], reader.num(cert.exports_verified),
      ...depths.map(depth => reader.num(cert.depth_histogram[depth] || 0)), reader.num(cert.max_checks)]);
    assert.equal(Object.values(cert.depth_histogram).reduce((sum, count) => sum + count, 0), cert.exports_verified);
    assert.ok(cert.max_checks <= config.group_budget);
  }
});

test('the replay offers assignment, every recorded check, selection and both frozen agents', () => {
  assert.deepEqual(eventsFor(null), []);
  if (replay == null) return;
  const events = eventsFor(replay);
  assert.equal(events[0].hash, '#replay/assignment');
  assert.equal(new Set(events.map(event => event.hash)).size, events.length);
  assert.equal(events.find(event => event.check === replay.focus_check).hash, '#replay/check/' + replay.focus_check);
  assert.equal(events.length, Math.max(...Object.values(replay.locators).map(path => path.checks.length)) + 4);
  assert.deepEqual(events.slice(-3).map(event => event.hash), ['#replay/selection', '#replay/repair/frozen', '#replay/repair/fresh']);
  assert.equal(replay.slot.export, replay.locators.guided.export);
  assert.equal(replay.slot.guided_depth, replay.locators.guided.checks.length);
  assert.equal(replay.slot.manifest_depth, replay.locators.halving.checks.length);
  assert.ok(replay.locators.guided.checks.length < replay.locators.guarded.checks.length);
  for (const path of Object.values(replay.locators)) {
    for (const casePair of Object.values(path.agents)) assert.equal(casePair.members.length, 2);
  }
});
