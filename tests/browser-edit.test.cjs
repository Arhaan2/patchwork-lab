const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const report = require('../benchmarks/edit-v1.json');
const {eventsFor, scoreRows} = require('../site/edit.js');
require('../site/edit-data.js');
const {scores, replay} = global.PATCHWORK_EDIT;

test('matched scorecards display pair repairs and regressions for each policy in each codebase', () => {
  assert.deepEqual(scores, report.scores);
  for (const domain of Object.values(scores.domains)) {
    const rows = scoreRows(domain);
    for (const [i, agent] of ['frozen', 'fresh'].entries()) {
      for (const [j, arm] of ['baseline', 'updated'].entries()) {
        const measured = domain.agents[agent][arm];
        assert.equal(rows[i].rows[0][j + 1], measured.pairs + ' / ' + domain.layouts);
        assert.equal(rows[i].rows[1][j + 1], String(measured.consumer_regressions));
      }
    }
  }
});

test('the replay compares the first failing checkpoint with its paired native episode', () => {
  assert.deepEqual(eventsFor(null), []);
  if (!replay) return assert.equal(scores.first_failure, null);
  for (const [key, value] of Object.entries(scores.first_failure)) assert.equal(replay[key], value);
  const events = eventsFor(replay);
  assert.equal(new Set(events.map(e => e.hash)).size, events.length);
  assert.deepEqual(events.filter(e => e.kind === 'check').map(e => e.step), replay.localization.checks);
  for (const arm of ['baseline', 'updated']) {
    const ep = replay.episodes[arm];
    assert.deepEqual(events.filter(e => e.kind === 'inspect').map(e => e.steps[arm]).filter(Boolean),
      ep.trace.filter(s => s.action.type === 'inspect'));
    assert.equal(ep.success, replay.pair.agents[replay.agent].find(s => s.member === replay.member)[arm].success);
  }
  assert.equal(replay.episodes[replay.arm].success, false);
  assert.ok(events.some(e => e.hash === '#replay/failure') && events.some(e => e.hash === '#replay/grade'));
});

test('the standalone edit study and matched replay have offline entry points', () => {
  const dir = path.resolve(__dirname, '../site');
  const home = fs.readFileSync(path.join(dir, 'index.html'), 'utf8');
  for (const hash of ['study','replay']) assert.ok(home.includes('href="edit.html#' + hash + '"'));
  assert.match(home, /src="edit-preview\.webp"/);
  assert.ok(fs.statSync(path.join(dir, 'edit-preview.webp')).size > 0);
  assert.match(fs.readFileSync(path.join(dir, 'transfer.html'), 'utf8'), /href="edit\.html#study"/);
  const page = fs.readFileSync(path.join(dir, 'edit.html'), 'utf8');
  for (const [, file] of page.matchAll(/(?:src|href)="([^"#]+?\.(?:css|js))"/g)) assert.ok(fs.existsSync(path.join(dir, file)), file);
});
