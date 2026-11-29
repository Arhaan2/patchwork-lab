const test = require('node:test');
const assert = require('node:assert/strict');
require('../site/localization-data.js');
const {frames, initialState, hashFor, parseEvent, scoreRows} = require('../site/localization.js');
const data = global.PATCHWORK_LOCALIZATION;

test('all four held-out recordings share the measured prefix and show only submitted repairs', () => {
  const pair = data.replay;
  const {checks, initial, selection, located} = pair.localization;
  const shown = frames(pair, 'frozen', 'a').slice(0, checks.length + 2);
  assert.deepEqual(shown[0].raw, initial);
  assert.deepEqual(shown.at(-1).raw, selection);
  let active = [0, initial.data.exports.length];
  for (const [i, check] of checks.entries()) {
    const frame = shown[i + 1];
    assert.deepEqual(frame.before, active);
    assert.deepEqual(frame.raw, check);
    const {start, stop} = check.action;
    const range = check.retained === 'tested' ? [start, stop] : [stop, active[1]];
    assert.equal(range[1] - range[0], check.after);
    assert.deepEqual(frame.after, range);
    active = range;
  }
  assert.equal(initial.data.exports[active[0]], selection.action.component);
  for (const agent of ['frozen','fresh']) {
    for (const member of ['a','b']) {
      const events = frames(pair, agent, member);
      assert.deepEqual(events.slice(0,shown.length), shown);
      for (const index of events.keys()) {
        const state = {agent,member,index};
        assert.deepEqual(parseEvent(hashFor(state),pair), state);
      }
      if (!located) {
        assert.equal(events.length, shown.length);
        continue;
      }
      const run = pair.agents[agent].members.find(item => item.member === member);
      assert.equal(events.length, shown.length + run.route.length + 2);
      assert.deepEqual(events.slice(shown.length,-2).map(item => item.selected), run.route);
      assert.deepEqual(events.at(-2).raw.action, run.trace.at(-1).action);
      assert.equal(events.at(-1).raw.data.passed, run.success);
    }
  }
});

test('conditional, control, pair and end-to-end results retain separate denominators', () => {
  const rows = scoreRows(data.scores);
  for (const [i,name] of ['frozen','fresh'].entries()) {
    const s = data.scores.policies[name], layouts = data.scores.layouts;
    assert.equal(rows[0][i+1], s.repair_success_given_localized + ' / ' + s.localized_episodes);
    assert.equal(rows[1][i+1], s.end_to_end_repairs + ' / ' + s.episodes);
    assert.equal(rows[2][i+1], s.both_repaired + ' / ' + layouts);
    assert.equal(rows[3][i+1], s.known_export_repairs + ' / ' + s.episodes);
  }
});

test('the first locator training failure ends at selection and has distinct permalinks', () => {
  const failure = data.training_replay;
  assert.equal(failure.phase,'training');
  const events = frames(failure,'locator','a'), selected = events.at(-1);
  assert.equal(failure.localization.located,false);
  assert.equal(selected.kind,'selection');
  assert.equal(selected.raw.terminated,true);
  assert.equal(events.some(event=>event.repairIndex!=null),false);
  assert.deepEqual(parseEvent('#training-failure',failure), initialState(failure));
  const error = events[initialState(failure).index].check;
  assert.notEqual(Boolean(error.failures), error.retained === 'tested');
  for (const index of events.keys()) {
    const state={agent:'locator',member:'a',index};
    assert.equal(hashFor(state), '#training-failure/'+(index+1));
    assert.deepEqual(parseEvent(hashFor(state),failure),state);
  }
});

test('a held-out localization miss and a repair miss open at their recorded decision', () => {
  const miss = data.training_replay;
  const failedSelection = {
    ...miss, phase:'test', first_failure:{...miss.first_failure, agent:'fresh', member:'b'}
  };
  assert.deepEqual(initialState(failedSelection),{agent:'fresh',member:'b',index:miss.first_failure.check});
  assert.equal(frames(failedSelection,'fresh','b').at(-1).kind,'selection');
  const failedPatch = {
    ...data.replay, first_failure:{agent:'frozen',member:'a',phase:'repair',level:9,reason:'patch scope'}
  };
  const state = initialState(failedPatch);
  assert.equal(frames(failedPatch,state.agent,state.member)[state.index].kind,'patch');
});
