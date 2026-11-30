const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {eventsFor, terminalAction, gradeText} = require('../site/source-patch.js');
const report = require('../benchmarks/source-patch-v1.json');
const recorded = require('../benchmarks/source-patch-replay.json');
require('../site/source-patch-data.js');

test('study scores and featured episode match the benchmark files', () => {
  const {scores, config, training, replay} = global.PATCHWORK_SOURCE_PATCH;
  assert.deepEqual([scores, config, training], [report.scores, report.config, report.training]);
  assert.deepEqual(replay, recorded);
  assert.equal(replay.replayed, true);
  if (scores.first_failure) {
    assert.equal(replay.selection, 'first_failure');
    for (const key of ['seed', 'member', 'agent', 'arm', 'phase', 'reason']) {
      assert.equal(replay[key], scores.first_failure[key]);
    }
  } else {
    assert.equal(replay.selection, 'first_success');
    assert.equal(replay.seed, report.cases[0].seed);
    for (const agent of config.agents) for (const arm of config.arms) {
      assert.equal(scores.agents[agent][arm].pairs, scores.layouts);
    }
  }
});

test('replay exposes native group checks and the actual submissions on both systems', () => {
  const events = eventsFor(recorded);
  assert.equal(new Set(events.map(event => event.hash)).size, events.length);
  assert.deepEqual(events.filter(e => e.kind === 'locate').map(e => e.step), recorded.localization);
  if (recorded.phase === 'localization') return;
  assert.deepEqual(events.filter(e => e.kind === 'patch').map(e => e.member).sort(), ['a', 'b']);
  for (const pair of Object.values(recorded.members)) {
    if (!terminalAction(pair.source) || !terminalAction(pair.numeric)) continue;
    const source = terminalAction(pair.source), numeric = terminalAction(pair.numeric);
    assert.equal(source.source, pair.source.source_after);
    assert.equal(source.edit, 'source');
    assert.equal(numeric.edit, 'factor');
    assert.equal(source.citation, numeric.citation);
    assert.deepEqual(source.evidence, numeric.evidence);
    for (const episode of Object.values(pair)) {
      assert.deepEqual(episode.grade, episode.steps.at(-1).observation.data);
      if (Number.isInteger(episode.grade.checks)) {
        assert.ok(gradeText(episode).includes((episode.grade.checks - episode.grade.failures) + ' / ' + episode.grade.checks));
        assert.equal(episode.passed, episode.grade.passed);
      }
    }
  }
  assert.ok(eventsFor({...recorded, phase: 'localization'}).every(e => e.kind === 'batch' || e.kind === 'locate'));
});

test('the study and replay are linked from the local site and all required assets exist', () => {
  const dir = path.join(__dirname, '../site');
  const read = name => fs.readFileSync(path.join(dir, name), 'utf8');
  assert.ok(read('governing.html').includes('href="source-patch.html#study"'));
  for (const anchor of ['study', 'replay']) {
    assert.ok(read('index.html').includes('href="source-patch.html#' + anchor + '"'));
  }
  const results = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/source-patch-v1.json';
  assert.ok(read('source-patch.html').includes('id="results-file" href="' + results + '"'));
  for (const [, asset] of read('source-patch.html').matchAll(/(?:src|href)="([^"#]+)(?:#[^"]*)?"/g)) {
    if (asset === results || asset === 'https://arhaan2.github.io/evalsim-site/') continue;
    assert.ok(fs.existsSync(path.join(dir, asset)), asset);
  }
});
