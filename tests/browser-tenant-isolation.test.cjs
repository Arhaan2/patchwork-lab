const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {eventsFor, manifestRows, featuredEvent} = require('../site/tenant-isolation.js');
const report = require('../benchmarks/tenant-isolation-v1.json');
const recorded = require('../benchmarks/tenant-isolation-replay.json');
require('../site/tenant-isolation-data.js');

test('tenant replay and scores come from the same recorded run', () => {
  const {scores, config, replay} = global.PATCHWORK_TENANT;
  assert.deepEqual([scores, config, replay], [report.scores, report.config, recorded]);
  assert.equal(scores.layouts, 64);
  assert.equal(replay.replayed, true);
  assert.equal(replay.selection, scores.first_failure ? 'first_failure' : 'first_success');
  for (const episodes of Object.values(replay.agents)) for (const episode of Object.values(episodes)) {
    const events = eventsFor(replay, episode);
    assert.deepEqual(events.filter(e => e.step).map(e => e.step), [...replay.localization, ...episode.steps]);
    assert.equal(new Set(events.map(e => e.key)).size, events.length);
    if (!episode.passed) continue;
    const checks = events.filter(e => e.check).map(e => e.check);
    assert.equal(featuredEvent(events,episode).check.consumer, 'target');
    assert.deepEqual(new Set(checks.map(v => v.consumer)), new Set(['target','inheriting','isolated']));
    for (const check of checks) {
      const rows = manifestRows(check);
      assert.deepEqual(rows.filter(r => r.after).map(r => r.id).sort(), [...check.after].sort());
      assert.deepEqual(rows.filter(r => r.before).map(r => r.id).sort(), [...check.before].sort());
      assert.deepEqual(rows.filter(r => r.authorized).map(r => r.id).sort(), [...check.expected].sort());
      assert.ok(rows.every(r => r.after === r.authorized));
    }
  }
});

test('viewer distinguishes authorized partner rows from foreign rows and surfaces a failed check', () => {
  const check = {records:[{id:'p',tenant:'partner'},{id:'x',tenant:'other'}], expected:['p'],before:['p','x'],after:['x']};
  const rows = manifestRows(check);
  assert.deepEqual(rows[0],{id:'p',tenant:'partner',authorized:true,before:true,after:false});
  assert.deepEqual(rows[1],{id:'x',tenant:'other',authorized:false,before:true,after:true});
  const wrong = {key:'manifest/2',check};
  assert.equal(featuredEvent([{key:'patch'},wrong],{passed:false}),wrong);
});

test('the tenant study and replay open offline from the lab and the preceding study', () => {
  const site = path.join(__dirname,'../site');
  const read = name => fs.readFileSync(path.join(site,name),'utf8');
  for (const suffix of ['study','replay']) assert.ok(read('index.html').includes('tenant-isolation.html#'+suffix));
  assert.ok(read('source-patch.html').includes('href="tenant-isolation.html#study"'));
  const results = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/tenant-isolation-v1.json';
  assert.ok(read('tenant-isolation.html').includes('id="results-file" href="' + results + '"'));
  for (const [,asset] of read('tenant-isolation.html').matchAll(/(?:src|href)="([^"#]+)(?:#[^"]*)?"/g)) {
    if (asset === results || asset === 'https://arhaan2.github.io/evalsim-site/') continue;
    assert.ok(fs.existsSync(path.join(site,asset)),asset);
  }
});
