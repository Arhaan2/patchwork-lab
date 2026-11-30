const test = require('node:test');
const assert = require('node:assert/strict');
require('../site/group-choice-data.js');
const {exportColors, hashFor, initialState, parseEvent, scoreRows, timeline} = require('../site/group-choice.js');
const data = global.PATCHWORK_GROUP_CHOICE;

test('the divergence opens on the first pair and first unequal set of tested exports', () => {
  const {replay,scores} = data;
  const first = scores.cases.find(row => row.first_divergent_check != null);
  if (!first) {
    assert.equal(replay.divergence,null);
    assert.equal(initialState(replay).index,0);
    return;
  }
  assert.equal(replay.seed,first.seed);
  const index = initialState(replay).index;
  assert.equal(index,first.first_divergent_check);
  const events = timeline(replay,'frozen','a');
  for (const event of events.slice(1,index+1)) {
    const {trained,halving} = event.lanes;
    assert.deepEqual(trained.before,halving.before);
    assert.deepEqual(trained.options,halving.options);
    assert.deepEqual(trained.clue,halving.clue);
    const other = new Set(halving.tested);
    const equal = trained.tested.length === other.size && trained.tested.every(id => other.has(id));
    assert.equal(equal,event.round !== index);
  }
});

test('each export square encodes actual group membership and the retained result', () => {
  for (const replay of [data.replay,data.failure_replay].filter(Boolean)) {
    for (const route of Object.values(replay.locators)) {
      const exports = route.initial.data.exports;
      for (const check of route.checks) {
        const colors = exportColors(exports,check);
        assert.equal(colors.length,exports.length);
        assert.deepEqual(exports.filter((id,i) => [1,3].includes(colors[i])),check.tested);
        assert.deepEqual(exports.filter((id,i) => [1,2].includes(colors[i])),check.retained);
        assert.equal(colors.filter(c => c===1).length,check.observation.data.failed ? check.tested.length : 0);
      }
    }
  }
});

test('both locator recordings keep their true lengths and native repair actions in shareable events', () => {
  for (const replay of [data.replay,data.failure_replay].filter(Boolean)) {
    for (const agent of ['frozen','fresh']) {
      for (const member of ['a','b']) {
        const events = timeline(replay,agent,member);
        for (const [index,event] of events.entries()) {
          const state = {agent,member,index};
          assert.deepEqual(parseEvent(hashFor(state,replay),replay),state);
          if (event.kind!=='group') continue;
          for (const [side,check] of Object.entries(event.lanes)) {
            assert.equal(check,replay.locators[side].checks[event.round-1] || null);
          }
        }
        for (const side of ['trained','halving']) {
          const route = replay.locators[side];
          const item = route.agents[agent].members.find(m => m.member===member);
          const repair = events.filter(e => e.kind==='repair').map(e => e.lanes[side]).filter(Boolean);
          if (!route.located) { assert.deepEqual(repair,[]); continue; }
          assert.deepEqual(repair.slice(0,-2).map(e => e.selected),item.route);
          assert.deepEqual(repair.at(-2).raw.action,item.trace.at(-1).action);
          assert.equal(repair.at(-1).raw.data.passed,item.success);
        }
      }
    }
    if (replay.selection==='first_localization_failure') {
      assert.equal(timeline(replay,'frozen','a')[initialState(replay).index].kind,'selection');
      assert.equal(replay.locators[replay.failed_locator].located,false);
      assert.ok(hashFor(initialState(replay),replay).startsWith('#first-miss/'));
    }
  }
});

test('cost, localization success and paired repair scores use every test layout', () => {
  const {scores} = data;
  const rows = scoreRows(scores);
  for (const [column, side] of ['trained','halving'].entries()) {
    const results = scores.cases.map(c => c.locators[side]);
    assert.equal(rows[0][column+1],results.filter(row => row.located).length+' / '+results.length);
    assert.equal(rows[1][column+1],results.reduce((n,row)=>n+row.checks,0).toLocaleString('en-US'));
    for (const [i, agent] of ['frozen','fresh'].entries()) {
      assert.equal(rows[3+i][column+1], results.reduce((n,row)=>n+row.repairs[agent].pairs,0)+' / '+results.length);
    }
  }
});

test('decision receipts match each recorded search result and grader verdict', () => {
  const {explainLane} = require('../site/group-choice.js');
  for (const replay of [data.replay, data.failure_replay].filter(Boolean)) {
    for (const agent of ['frozen', 'fresh']) for (const member of ['a', 'b']) {
      for (const event of timeline(replay, agent, member)) for (const [side, route] of Object.entries(replay.locators)) {
        const rows = explainLane(route, event, side);
        assert.equal(rows.length, 3);
        assert.ok(rows.every(row => row && !/undefined|NaN/.test(row)));
        const lane = event.lanes?.[side];
        if (event.kind === 'group' && lane) {
          assert.equal(rows[1], lane.before.length.toLocaleString('en-US') + ' → ' + lane.retained.length.toLocaleString('en-US') + ' candidates.');
          assert.ok(rows[2].includes(lane.observation.data.failed ? 'contains the failure' : 'group passed'));
        }
        if (lane?.kind === 'verdict') assert.ok(rows[2].includes(lane.raw.data.checks + ' behavioral checks'));
      }
    }
  }
});
