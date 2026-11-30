const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {current, eventsFor, link, scoreRows} = require('../site/grant-source.js');

const site = path.join(__dirname, '..', 'site');
const read = name => fs.readFileSync(path.join(site, name), 'utf8');

test('failure and success links open the correct recorded event, agent and condition', () => {
  const episode = {steps: [{action: 'read', detail: 'contents of a test fixture'}]};
  const replay = {reason: 'first_failure', agent: 'fresh', arm: 'blind',
    episodes: {fresh: {blind: episode}, frozen: {hinted: episode}}};
  const selected = hash => {
    const s = current(replay, hash);
    return [s.agent, s.arm, s.events[s.index].id];
  };
  assert.deepEqual(selected('#replay'), ['fresh', 'blind', 'checks']);
  assert.deepEqual(selected('#replay/__proto__/constructor/patch'), ['fresh', 'blind', 'checks']);
  assert.deepEqual(selected(link('frozen', 'hinted', 'action-1')), ['frozen', 'hinted', 'action-1']);
  assert.deepEqual(selected(link('frozen', 'hinted', 'action-15')), ['frozen', 'hinted', 'report']);
  replay.reason = 'first_success';
  assert.deepEqual(selected('#replay'), ['fresh', 'blind', 'report']);
});

test('the reader exposes the recorded patch and checks for all four arms of the chosen case', () => {
  const sandbox = {};
  sandbox.window = sandbox;
  vm.runInNewContext(read('grant-source-data.js'), sandbox);
  const {summary, replay} = JSON.parse(JSON.stringify(sandbox.GRANT_SOURCE_STUDY));
  const benchmark = path.join(__dirname, '..', 'benchmarks');
  const report = JSON.parse(fs.readFileSync(path.join(benchmark, 'grant-source-v1.json'), 'utf8'));
  const savedReplay = JSON.parse(fs.readFileSync(path.join(benchmark, 'grant-source-replay.json'), 'utf8'));
  assert.deepEqual(summary, report.summary);
  assert.deepEqual(replay, savedReplay);
  assert.equal(summary.pairs, 64);
  assert.equal(summary.endpoints, 1000);
  for (const agent of ['frozen', 'fresh']) {
    const score = summary.agents[agent];
    const paired = score.paired;
    assert.equal(paired.both + paired.hint_only + paired.blind_only + paired.neither, summary.pairs);
    assert.equal(score.blind.pairs, paired.both + paired.blind_only);
    assert.equal(score.hinted.pairs, paired.both + paired.hint_only);
    assert.equal(scoreRows(score, summary.pairs).length, 7);
    for (const arm of ['blind', 'hinted']) {
      const ep = replay.episodes[agent][arm];
      assert.equal(typeof ep.success, 'boolean');
      assert.equal(typeof ep.patch, 'string');
      assert.ok(ep.actions <= summary.budget);
      assert.ok(Object.keys(ep.grade.checks).length);
      for (const check of Object.values(ep.grade.checks)) assert.ok(check.passed <= check.total);
      const events = eventsFor(ep);
      assert.deepEqual(events.filter(e => e.step).map(e => e.step), ep.steps);
      assert.deepEqual(events.slice(-2).map(e => e.id), ['patch', 'checks']);
      for (const e of events) {
        const s = current(replay, link(agent, arm, e.id));
        assert.equal(s.events[s.index].id, e.id);
        assert.equal(s.episode, ep);
      }
    }
  }
  assert.equal(replay.episodes[replay.agent][replay.arm].success, replay.reason !== 'first_failure');
  const html = read('grant-source.html');
  for (const [, asset] of html.matchAll(/(?:src|href)="([^"#]+)"/g)) {
    if (!asset.startsWith('https://')) assert.ok(fs.existsSync(path.join(site, asset)), asset);
  }
});
