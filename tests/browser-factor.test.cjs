const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {arms, scoreRows, eventsFor, describeAction} = require('../site/factor.js');
require('../site/factor-data.js');
const {scores, replay} = global.PATCHWORK_FACTOR;
const report = require('../benchmarks/factor-v1.json');

test('defect scores count pairs and the masked run reports its own native regressions', () => {
  assert.deepEqual(scores, report.scores);
  for (const agent of ['frozen', 'fresh']) {
    const rows = scoreRows(scores.mixed, agent);
    for (const [i, name] of Object.keys(arms).entries()) {
      for (const [j, defect] of ['direction', 'factor'].entries()) {
        const cohort = scores.mixed.by_defect[defect];
        assert.equal(rows[j][i + 1], cohort.agents[agent][name].pairs + ' / ' + cohort.layouts);
      }
      assert.equal(rows[3][i + 1], String(scores.mixed.agents[agent][name].consumer_regressions));
    }
  }
  const e = scores.mixed.ambiguity_example;
  assert.ok(e.witness_factors.some(f => f !== e.contract_factor));
  for (const f of e.witness_factors) assert.equal(Math.floor(e.reading / f), e.expected);
});

test('first failure replay preserves numeric submissions and links each recorded event', () => {
  assert.deepEqual(eventsFor(null), []);
  if (!replay) return assert.equal(scores.first_failure, null);
  for (const [k, value] of Object.entries(scores.first_failure)) assert.equal(replay[k], value);
  assert.equal(replay.episodes[replay.arm].success, false);
  const e = eventsFor(replay);
  assert.equal(new Set(e.map(x => x.hash)).size, e.length);
  assert.deepEqual(e.filter(x => x.kind === 'check').map(x => x.step), replay.localization.checks);
  for (const ep of Object.values(replay.episodes)) {
    const action = ep.trace.find(x => x.action.type === 'submit')?.action;
    if (action?.edit === 'factor') assert.ok(describeAction(action).includes(action.factor.toLocaleString('en-US')));
    else assert.ok(describeAction(action).length > 0);
  }
  assert.ok(e.some(x => x.hash === '#replay/failure'));
  assert.ok(e.some(x => x.hash === '#replay/control'));
  if (scores.first_masked_failure) {
    assert.ok(e.some(x => x.hash === '#replay/masked'));
    const m = replay.masked_example;
    assert.equal(m.seed, scores.first_masked_failure.seed);
    assert.ok(m.episodes.masked.grade.examples.some(x => x.actual !== x.expected));
    assert.equal(m.episodes.updated.grade.failures, 0);
  }
});

test('study and replay can be opened offline from the homepage and the preceding study', () => {
  const dir = path.join(__dirname, '../site');
  const home = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
  for (const anchor of ['study','replay']) assert.ok(home.includes('href="factor.html#' + anchor + '"'));
  assert.ok(fs.statSync(path.join(dir, 'factor-preview.webp')).size > 0);
  assert.match(fs.readFileSync(path.join(dir, 'edit.html'),'utf8'), /href="factor\.html#study"/);
  const page = fs.readFileSync(path.join(dir, 'factor.html'),'utf8');
  for (const hit of page.matchAll(/(?:src|href)="([^"#]+\.(?:js|css))"/g)) assert.ok(fs.existsSync(path.join(dir, hit[1])));
});
