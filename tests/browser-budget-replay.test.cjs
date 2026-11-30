const test = require('node:test');
const assert = require('node:assert/strict');
require('../site/budget-data.js');
const {scoreRows, replayEvents, selectedIndex} = require('../site/budget.js');
const data = global.PATCHWORK_BUDGET;

test('both comparison tables use the recorded total checks and paired repair counts', () => {
  for (const result of Object.values(data.scores)) {
    const rows = scoreRows(result);
    for (const [index, side] of ['guarded', 'halving'].entries()) {
      const locator = result.locators[side], column = index + 1;
      assert.equal(rows[0][column], locator.checks.toLocaleString('en-US'));
      assert.equal(rows[1][column], (locator.checks / result.layouts).toFixed(2));
      assert.equal(rows[2][column], locator.located + ' / ' + result.layouts);
      for (const [i, agent] of ['frozen', 'fresh'].entries()) {
        assert.equal(rows[3 + i][column], locator.repairs[agent].pairs + ' / ' + result.layouts);
      }
    }
  }
});

test('the replay opens on the first rejected choice and links to every recorded check and the repair outcome', () => {
  const replay = data.replay;
  const events = replayEvents(replay);
  const first = data.scores.original.first_rejection ?? data.scores.fresh.first_rejection;
  const initial = selectedIndex(events, replay, '#replay');
  assert.equal(first.seed, replay.seed);
  assert.equal(events[initial].check.check, first.check);
  assert.equal(selectedIndex(events, replay, '#replay/check/invalid'), initial);
  assert.equal(events[initial].check.group, replay.chosen.group);
  assert.ok(Math.max(replay.proposed.tested_count, replay.proposed.complement_count) > replay.capacity);
  assert.ok(Math.max(replay.chosen.tested_count, replay.chosen.complement_count) <= replay.capacity);
  assert.equal(events.length, replay.checks.length + 1);
  for (const [i, event] of events.entries()) {
    assert.equal(selectedIndex(events, replay, event.hash), i);
    if (event.check) assert.deepEqual(event.check, replay.checks[i]);
  }
  assert.equal(events.at(-1).hash, '#replay/selection');
  assert.equal(events.at(-2).check.retained_count, 1);
});
