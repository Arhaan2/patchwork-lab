const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {eventsFor, scoreRows} = require('../site/governing.js');
require('../site/governing-data.js');
const report = require('../benchmarks/governing-v1.json');
const {replay, scores} = global.PATCHWORK_GOVERNING;

test('the 3,000-pair follow-up matches its recorded grades and identifies the earlier replay', () => {
  const scale = require('../benchmarks/governing-scale-v1.json');
  const html = fs.readFileSync(path.join(__dirname, '../site/governing.html'), 'utf8');
  const section = html.match(/<section[^>]* id="scale-results"[\s\S]*?<\/section>/)[0];
  const count = n => n.toLocaleString('en-US');
  assert.ok(html.includes('href="#scale-results"'));
  for (const agent of Object.values(scale.scores.agents)) {
    assert.equal(agent.pairs, scale.scores.layouts);
    assert.ok(section.includes('repaired all ' + count(agent.pairs) + ' pairs'));
    assert.equal(agent.cited, agent.episodes);
    assert.ok(section.includes('all ' + count(agent.cited) + ' episodes'));
    assert.ok(section.includes(count(agent.checks) + ' behavioral checks'));
    assert.equal(agent.failures, 0);
    assert.equal(agent.consumer_regressions, 0);
  }
  const episodes = Object.values(scale.scores.agents).reduce((n, agent) => n + agent.episodes, 0);
  assert.equal(scale.scores.first_failure, null);
  assert.ok(section.includes('All ' + count(episodes) + ' episodes passed'));
  assert.ok(section.includes('href="#replay/split">earlier pilot replay'));
});

test('the scorecard distinguishes an effective numeric repair from verified attribution', () => {
  assert.deepEqual(scores, report.scores);
  for (const agent of ['frozen', 'fresh']) {
    const measured = scores.governing.agents[agent], rows = scoreRows(measured);
    for (const [i, arm] of ['baseline', 'updated'].entries()) {
      assert.equal(rows[1][i+1], measured[arm].cited + ' / ' + measured[arm].episodes);
      assert.equal(rows[2][i+1], measured[arm].behavioral_passes + ' / ' + measured[arm].episodes);
      assert.equal(rows[4][i+1], String(measured[arm].consumer_regressions));
    }
  }
});

test('paired replay follows the published schema mapping and native witness outcomes', () => {
  assert.deepEqual(eventsFor(null), []);
  assert.equal(replay.selection, 'first_failure');
  assert.equal(replay.members[replay.member][replay.arm].success, false);
  const {a, b} = replay.decisions;
  assert.deepEqual(a.options, b.options);
  assert.notEqual(a.active_schema, b.active_schema);
  assert.notEqual(a.expected_factor, b.expected_factor);
  for (const m of ['a','b']) {
    const d = replay.decisions[m];
    assert.equal(d.options.find(o => o.schema === d.active_schema).component, d.expected_contract);
    assert.equal(Math.floor(replay.reading / d.expected_factor), replay.expected);
    for (const arm of ['baseline','updated']) {
      const ep = replay.members[m][arm], choice = d[arm];
      assert.deepEqual(choice.boundary, ep.grade.boundary);
      assert.equal(choice.boundary.expected, Math.floor(1023 / d.expected_factor));
      assert.equal(choice.passed, ep.grade.passed);
      assert.equal(choice.citation, ep.grade.cited_contract);
    }
  }
  const events = eventsFor(replay), hashes = events.map(e => e.hash);
  assert.equal(new Set(hashes).size, hashes.length);
  for (const h of ['split','failure','grades','reference']) assert.ok(hashes.includes('#replay/' + h));
  assert.deepEqual(events.filter(e => e.kind === 'check').map(e => e.step), replay.localization.checks);
});

test('new study, episode and preceding study remain accessible offline', () => {
  const dir = path.join(__dirname, '../site');
  const read = name => fs.readFileSync(path.join(dir,name),'utf8');
  for (const target of ['governing.html#study','governing.html#replay','governing.html#replay/split']) {
    assert.ok(read('index.html').includes('href="' + target + '"'));
  }
  assert.ok(read('factor.html').includes('href="governing.html#study"'));
  for (const hit of read('governing.html').matchAll(/(?:src|href)="([^"#]+\.(?:js|css))"/g)) {
    assert.ok(fs.existsSync(path.join(dir,hit[1])));
  }
  assert.ok(fs.statSync(path.join(dir, 'governing-preview.webp')).size > 0);
});
