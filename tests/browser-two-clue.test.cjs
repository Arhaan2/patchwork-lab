const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {arms, eventsFor, headline} = require('../site/two-clue.js');
const reader = require('../site/locator-reader.js');
require('../site/two-clue-data.js');
const {config, scores, replay} = global.PATCHWORK_TWO_CLUE;
const results = require('../benchmarks/two-clue-v1.json');

test('the scorecard uses the paired savings and both frozen repair outcomes', () => {
  const rows = reader.measures(scores, arms);
  for (const [i, arm] of Object.keys(arms).entries()) {
    const locator = scores.locators[arm];
    assert.equal(rows[0][i + 1], reader.num(locator.checks));
    for (const [j, agent] of ['frozen', 'fresh'].entries()) {
      assert.equal(rows[3 + j][i + 1], reader.ratio(locator.repairs[agent].pairs, scores.layouts));
      assert.equal(rows[5 + j][i + 1], reader.num(locator.repairs[agent].regressions));
    }
  }
  assert.equal(scores.paired.total_saved, scores.locators.one.checks - scores.locators.two.checks);
  assert.match(headline(1), /1 fewer check across/);
  assert.match(headline(-3), /3 more checks/);
  assert.match(headline(0), /same total/);
});

test('the replay opens the earliest real change and preserves its group checks and repairs', () => {
  const first = results.scores.cases.find(row => row.change !== 'unchanged');
  assert.deepEqual(eventsFor(null), []);
  if (!first) return assert.equal(replay, null);
  assert.equal(replay.seed, first.seed);
  assert.equal(replay.change, first.change);
  assert.equal(replay.slot.one.depth - replay.slot.two.depth, replay.change === 'promotion' ? 1 : -1);
  const events = eventsFor(replay);
  assert.deepEqual(events.map(event => event.hash), ['#replay/assignment',
    ...Array.from({length: config.group_budget}, (_, i) => '#replay/check/' + (i + 1)),
    '#replay/selection', '#replay/repair/frozen', '#replay/repair/fresh']);
  const target = replay.target_export;
  for (const arm of Object.keys(arms)) {
    const slot = replay.slot[arm], locator = replay.locators[arm];
    assert.equal(slot.short_slot_exports.length, 24);
    assert.equal(slot.short_slot_exports.includes(target), slot.short);
    assert.equal(slot.rank <= 24, slot.short);
    assert.equal(slot.depth, locator.checks.length);
    assert.equal(locator.export, target);
    for (const agent of Object.values(locator.agents)) {
      assert.deepEqual(agent.members.map(m => m.member), ['a', 'b']);
    }
  }
  for (const [clue, key] of [[replay.clue, 'primary_member'], [replay.secondary_clue, 'secondary_member']]) {
    assert.equal(replay.cohorts[clue.signal].includes(target), replay.slot.two[key]);
  }
});

test('the homepage, prior study and offline preview lead to the paired pilot', () => {
  const root = path.resolve(__dirname, '../site');
  const home = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  const prior = fs.readFileSync(path.join(root, 'membership-scale.html'), 'utf8');
  for (const page of [home, prior]) assert.match(page, /href="two-clue\.html#study"/);
  assert.match(home, /href="two-clue\.html#replay"/);
  assert.match(home, /src="two-clue-preview\.webp"/);
  assert.ok(fs.statSync(path.join(root, 'two-clue-preview.webp')).size > 0);
});
