const test = require('node:test');
const assert = require('node:assert/strict');
global.window = global;
require('../site/scale-data.js');
require('../site/profile-lookup.js');
require('../site/consumer-contract.js');
const {frames} = require('../site/revision-ui.js');
const {snapshot} = require('../site/registry-map.js');
const {initialEvent, hashFor, parseEvent, scores, selectionText} = require('../site/scale.js');
const data = global.PATCHWORK_SCALE;

test('every selectable scaled record and map station reflects the stored observation', () => {
  const replay = data.replay;
  for (const agent of ['frozen', 'fresh']) {
    const pair = replay.agents[agent];
    for (const member of pair.members) {
      const events = frames(member);
      assert.equal(events.length, 11);
      for (const [i, frame] of events.entries()) {
        const state = {agent, member: member.member, index: i};
        assert.deepEqual(parseEvent(hashFor(state), replay), state);
        const route = snapshot(pair, i).stops.filter(stop => stop.members.includes(member.member));
        assert.ok(route.filter(stop => !stop.reached).every(stop => !stop.record && !stop.scope));
        if (frame.kind === 'inspect') {
          const candidates = member.trace[i - 1].decision.candidates;
          assert.equal(frame.choices.length, candidates.length);
          assert.equal(frame.choices.find(link => link.chosen).component, member.route[i - 1]);
          assert.equal(route.find(stop => stop.frame === i).record, member.route[i - 1]);
        } else if (frame.kind === 'patch') {
          assert.equal(frame.contract.scope, member.scope);
          assert.deepEqual(frame.raw.action, member.trace.at(-1).action);
        } else if (frame.kind === 'verdict') {
          assert.equal(frame.raw.data.passed, member.success);
          assert.equal(frame.raw.data.sibling_regressions, member.sibling_regressions);
        }
      }
    }
  }
});

test('study comparisons use the selected split and replay selection from its measured run', () => {
  for (const split of ['test', 'validation']) {
    const result = data[split];
    const rows = scores(result);
    assert.ok(rows.every(row => row.length === 3 && row.every(cell => !String(cell).includes('NaN'))));
    assert.deepEqual(rows.find(row => row[0] === 'Healthy consumer regressions').slice(1),
      ['frozen', 'fresh'].map(agent => result.policies[agent].sibling_regressions.toLocaleString('en-US')));
  }
  const {first_failure: fail} = data.replay;
  const state = initialEvent(data.replay);
  assert.deepEqual(parseEvent('#replay/fresh/z/99', data.replay), state);
  if (fail) {
    assert.equal(state.agent, fail.agent);
    assert.equal(state.member, fail.member);
    assert.match(selectionText(data), new RegExp(String(fail.seed)));
  } else {
    assert.match(selectionText(data), /passed every test and validation episode/);
    for (const split of ['test', 'validation']) {
      for (const score of Object.values(data[split].policies)) assert.equal(score.full_repairs, score.episodes);
    }
  }
});

test('a route, patch or grader failure opens at the corresponding event for the failing run', () => {
  for (const [level, reason, index] of [[1, 'manifest', 1], [8, 'consumer', 8], [9, 'patch scope', 9], [9, 'behavioral checks or citations', 10]]) {
    const first_failure = {agent: 'fresh', member: 'b', seed: 2100, split: 'validation', level, reason};
    const replay = {seed: 2100, first_failure};
    assert.deepEqual(parseEvent('#replay', replay), {agent: 'fresh', member: 'b', index});
    assert.match(selectionText({replay}), /Validation layout 2100/);
  }
});
