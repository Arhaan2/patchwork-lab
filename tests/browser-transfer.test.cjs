const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {scoreRows, eventsFor} = require('../site/transfer.js');
const report = require('../benchmarks/transfer-v1.json');
require('../site/transfer-data.js');
const {scores, replay} = global.PATCHWORK_TRANSFER;

test('transfer study shows the actual grades for both frozen agents', () => {
  const rows = scoreRows(scores);
  for (const [i, key] of ['frozen', 'fresh'].entries()) {
    const actual = report.scores.agents[key];
    assert.equal(rows[0][i + 1], actual.pairs + ' / ' + scores.layouts);
    assert.equal(rows[2][i + 1], String(actual.submitted));
    assert.equal(rows[3][i + 1], actual.route_complete + ' / ' + actual.episodes);
    assert.equal(rows[4][i + 1], actual.scope_correct + ' / ' + actual.episodes);
  }
  assert.deepEqual(scores.control, report.scores.control);
});

test('the transfer replay identifies the first failed member and links its original actions', () => {
  assert.deepEqual(eventsFor(null), []);
  if (!replay) return assert.equal(scores.first_failure, null);
  let first;
  for (const pair of report.cases) {
    for (const agent of ['frozen', 'fresh']) {
      const member = pair.agents[agent].find(system => !system.success);
      if (member) { first = [pair.seed, agent, member.member]; break; }
    }
    if (first) break;
  }
  assert.deepEqual([replay.seed, replay.agent, replay.member], first);
  const events = eventsFor(replay);
  assert.equal(new Set(events.map(e => e.hash)).size, events.length);
  assert.deepEqual(events.filter(e => e.kind === 'check').map(e => e.step), replay.localization.checks);
  assert.deepEqual(events.filter(e => e.kind === 'agent').map(e => e.step), replay.episode.trace);
  assert.equal(events.find(e => e.kind === 'failure').hash, '#replay/failure');
  assert.ok(replay.control.success);
  assert.equal(replay.pair.agents.frozen.length, 2);
  assert.equal(replay.pair.agents.fresh.length, 2);
});

test('the standalone study and replay are accessible from existing studies', () => {
  const site = path.resolve(__dirname, '../site');
  const home = fs.readFileSync(path.join(site, 'index.html'), 'utf8');
  for (const anchor of ['study', 'replay']) assert.ok(home.includes('href="transfer.html#' + anchor + '"'));
  assert.match(home, /src="transfer-preview\.webp"/);
  assert.ok(fs.statSync(path.join(site, 'transfer-preview.webp')).size > 0);
  assert.match(fs.readFileSync(path.join(site, 'two-clue.html'), 'utf8'), /href="transfer\.html#study"/);
  const page = fs.readFileSync(path.join(site, 'transfer.html'), 'utf8');
  for (const [, src] of page.matchAll(/(?:src|href)="([^"#]+?\.(?:css|js))"/g)) {
    assert.ok(fs.existsSync(path.join(site, src)), src);
  }
});
