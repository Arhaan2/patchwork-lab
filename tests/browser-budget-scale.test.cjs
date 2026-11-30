const test = require('node:test');
const assert = require('node:assert/strict');
require('../site/budget-scale-data.js');
const {featuredHash, itinerary, measures, selectionCause} = require('../site/budget-scale.js');
const {scores, replay} = global.PATCHWORK_BUDGET_SCALE;

test('the paired scorecard uses the two arms and the verified repairs for each frozen agent', () => {
  const rows = measures(scores);
  for (const [i, arm] of ['guarded', 'halving'].entries()) {
    const result = scores.locators[arm], column = i + 1;
    assert.equal(rows[0][column], result.checks.toLocaleString('en-US'));
    assert.equal(rows[1][column], result.mean_checks.toFixed(3));
    for (const [index, agent] of ['frozen', 'fresh'].entries()) {
      assert.equal(rows[3 + index][column], result.repairs[agent].pairs.toLocaleString('en-US') + ' / 3,000');
      assert.equal(rows[5 + index][column], result.repairs[agent].regressions.toLocaleString('en-US'));
    }
  }
  const paired = scores.paired;
  assert.equal(paired.total_saved, scores.locators.halving.checks - scores.locators.guarded.checks);
  assert.equal(paired.fewer + paired.equal + paired.more, scores.layouts);
});

test('replay opens on the recorded qualifying decision and includes the longer path and both repairs', () => {
  const events = itinerary(replay);
  assert.equal(new Set(events.map(e => e.hash)).size, events.length);
  assert.deepEqual(events.slice(-3).map(e => e.hash), ['#replay/selection', '#replay/repair/frozen', '#replay/repair/fresh']);
  const focus = events.find(e => e.hash === featuredHash(replay));
  assert.ok(focus);
  const {guarded, halving} = replay.locators;
  assert.equal(events.length, 3 + Math.max(guarded.checks.length, halving.checks.length));
  if (scores.first_failure) {
    assert.equal(replay.seed, scores.first_failure.seed);
    assert.match(selectionCause(replay), /First failure/);
  } else {
    assert.equal(replay.seed, scores.first_saving.seed);
    assert.equal(focus.check, scores.first_saving.check);
    const clue = guarded.checks[focus.check - 1], half = halving.checks[focus.check - 1];
    assert.notEqual(clue.group, half.group);
    assert.equal(clue.before_count, half.before_count);
    assert.ok(clue.capacity >= Math.max(clue.tested_count, clue.complement_count));
    assert.equal(guarded.export, halving.export);
    assert.ok(guarded.checks.length < halving.checks.length);
    assert.match(selectionCause(replay), /First safe saving/);
  }
});

test('search and repair failures open at their actual handoff or frozen investigator', () => {
  const candidate = {selection: 'first_failure', focus_check: null, failure: {phase: 'location', locator: 'halving'}};
  assert.equal(featuredHash(candidate), '#replay/selection');
  assert.match(selectionCause(candidate), /Halving/);
  candidate.failure = {phase: 'repair', locator: 'guarded', agent: 'fresh', member: 'b'};
  assert.equal(featuredHash(candidate), '#replay/repair/fresh');
  assert.match(selectionCause(candidate), /scale-trained.*system B.*fallback/);
});
