const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {current, eventsFor, scoreRows, link} = require('../site/unnamed-grant.js');
const base = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(base, file), 'utf8');

test('first failure opens on the failed stage and deep links select the recorded event', () => {
  const ep = {group_steps: [{number: 1}], steps: [], success: false, actions: 0, failure_stage: 'localization'};
  const replay = {agent: 'frozen', arm: 'unnamed', reason: 'first_failure', episodes: {frozen: {unnamed: ep}}};
  const selected = hash => {
    const state = current(replay, hash);
    return state.events[state.index].id;
  };
  assert.equal(selected('#replay'), 'selection');
  assert.equal(selected('#replay/toString/constructor/patch'), 'selection');
  assert.equal(selected(link('frozen', 'unnamed', 'group-1')), 'group-1');
  assert.equal(selected(link('frozen', 'unnamed', 'unrecorded')), 'report');
  assert.ok(!eventsFor(ep).some(event => event.id === 'patch'));
  ep.failure_stage = 'repair';
  assert.equal(selected('#replay'), 'checks');
  replay.reason = 'first_success';
  ep.success = true;
  assert.equal(selected('#replay'), 'report');
});

test('online and offline readers present the recorded group checks, source edit and paired scores', () => {
  const ctx = {window: {}};
  vm.runInNewContext(read('site/unnamed-grant-data.js'), ctx);
  const {summary, replay} = JSON.parse(JSON.stringify(ctx.window.UNNAMED_GRANT_STUDY));
  assert.deepEqual(summary, JSON.parse(read('benchmarks/unnamed-grant-v1.json')).summary);
  assert.deepEqual(replay, JSON.parse(read('benchmarks/unnamed-grant-replay.json')));
  assert.equal(summary.pairs, 64);
  for (const agent of ['frozen', 'fresh']) {
    const scores = summary.agents[agent];
    assert.equal(scores.paired.both + scores.paired.unnamed_only, scores.unnamed.pairs);
    assert.equal(scores.paired.both + scores.paired.named_only, scores.named.pairs);
    assert.equal(scoreRows(scores, summary.pairs)[0][0], 'Pairs fully repaired');
    const {named, unnamed} = replay.episodes[agent];
    assert.ok(!unnamed.report.includes(named.selected_route));
    assert.ok(named.report.includes(named.selected_route));
    for (const arm of ['unnamed', 'named']) {
      const ep = replay.episodes[agent][arm];
      const events = eventsFor(ep);
      assert.deepEqual(events.filter(e => e.group).map(e => e.group), ep.group_steps);
      assert.deepEqual(events.filter(e => e.step).map(e => e.step), ep.steps);
      assert.equal(ep.group_steps.length, ep.group_checks);
      assert.ok(ep.group_checks <= summary.group_budget);
      assert.ok(ep.actions <= summary.repair_budget);
      assert.equal(ep.group_steps.reduce((n,g) => n + g.checked, 0), ep.endpoint_executions);
      assert.equal(events.at(-1).id, 'checks');
      for (const event of events) {
        const selected = current(replay, link(agent, arm, event.id));
        assert.equal(selected.ep, ep);
        assert.equal(selected.events[selected.index].id, event.id);
      }
    }
  }
  assert.equal(replay.episodes[replay.agent][replay.arm].success, replay.reason === 'first_success');
  for (const [, file] of read('site/unnamed-grant.html').matchAll(/(?:src|href)="([^"#]+)"/g)) {
    if (!file.startsWith('https://')) assert.ok(fs.existsSync(path.join(base, 'site', file)), file);
  }
});
