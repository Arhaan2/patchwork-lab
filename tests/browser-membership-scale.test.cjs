const test = require('node:test');
const assert = require('node:assert/strict');
const {arms, depthRows, eventsFor, featuredEvent, fallbackRows} = require('../site/membership.js');
const reader = require('../site/locator-reader.js');

test('the scaled replay can focus on a loss, a tie with fallback, or any failure phase', () => {
  const rec = {selection: 'first_count_difference', focus_check: 9, locators: {}};
  for (const [arm, length] of [['guided', 10], ['guarded', 9], ['halving', 9]]) {
    rec.locators[arm] = {checks: Array.from({length}), located: true};
  }
  assert.match(featuredEvent(rec).reason, /Clue-guided used 10 checks.*Fallback used 9 checks.*Halving used 9 checks/);
  rec.locators.guarded.checks.push({});
  assert.equal(featuredEvent(rec).label, 'first cost difference');
  assert.equal(featuredEvent(rec).hash, '#replay/check/9');
  assert.equal(featuredEvent(null), null);
  for (const [phase, hash] of [['location', '#replay/selection'], ['repair', '#replay/repair/fresh'], ['bound', '#replay/bound']]) {
    const failure = {phase, locator: 'halving', agent: 'fresh', member: 'b'};
    const failed = {...rec, selection: 'first_failure', failure};
    assert.equal(featuredEvent(failed).hash, hash);
    assert.ok(eventsFor(failed).some(e => e.hash === hash));
  }
});

test('the published scorecard uses both other locators against the same fallback', () => {
  require('../site/membership-scale-data.js');
  const {config, scores} = global.PATCHWORK_MEMBERSHIP_SCALE;
  const rows = fallbackRows(scores.paired);
  for (const [i, key] of ['guided','halving'].entries()) {
    const paired = scores.paired[key + '_vs_guarded'];
    assert.equal(paired.total_saved, scores.locators.guarded.checks - scores.locators[key].checks);
    assert.equal(paired.fewer + paired.equal + paired.more, scores.layouts);
    assert.deepEqual(rows[i], [arms[key], reader.num(paired.total_saved),
      [paired.fewer, paired.equal, paired.more].map(reader.num).join(' / '), paired.mean_saved.toFixed(4),
      paired.interval.lower.toFixed(4) + ' to ' + paired.interval.upper.toFixed(4)]);
  }
  const {depths, rows: depthTable} = depthRows(scores.bound, true);
  for (const [i, arm] of Object.keys(arms).entries()) {
    const bound = scores.bound[arm];
    assert.equal(depthTable[i].at(-1), reader.num(bound.failed_layouts));
    assert.equal(depths.reduce((n,d) => n + (bound.depth_histogram[d] || 0), 0), bound.exports_verified);
    if (!bound.failed_layouts) assert.equal(bound.exports_verified, scores.layouts * config.exports_per_layout);
  }
});

test('the featured event opens the earliest failure or the earliest unequal check counts', () => {
  require('../site/membership-scale-data.js');
  const {scores, replay} = global.PATCHWORK_MEMBERSHIP_SCALE;
  const featured = scores.first_failure || scores.first_difference;
  if (!featured) {
    assert.equal(replay, null);
    return;
  }
  assert.equal(replay.seed, featured.seed);
  assert.equal(replay.selection, scores.first_failure ? 'first_failure' : 'first_count_difference');
  const events = eventsFor(replay);
  assert.ok(events.some(e => e.hash === featuredEvent(replay).hash));
  if (scores.first_failure) return;
  assert.equal(replay.focus_check, Math.min(...Object.values(replay.counts)));
  assert.ok(new Set(Object.values(replay.counts)).size > 1);
  for (const [arm, path] of Object.entries(replay.locators)) {
    assert.equal(path.checks.length, replay.counts[arm]);
    for (const label of ['frozen', 'fresh']) {
      assert.deepEqual(path.agents[label].members.map(m => m.member), ['a', 'b']);
      assert.ok(path.agents[label].members.every(m => m.success));
    }
  }
});
