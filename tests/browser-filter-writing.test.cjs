const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {checkFor,grantRows,eventsFor} = require('../site/filter-writing.js');
const report = require('../benchmarks/filter-writing-v1.json');
const replay = require('../benchmarks/filter-writing-replay.json');
require('../site/filter-writing-data.js');

test('the replay compares the exact same target partner row in both native grants and methods', () => {
  const browser = global.PATCHWORK_FILTER_WRITING;
  assert.deepEqual([browser.config,browser.scores,browser.replay],[report.config,report.scores,replay]);
  assert.equal(replay.replayed,true);
  if (report.scores.first_failure) {
    for (const [key,val] of Object.entries(report.scores.first_failure)) assert.equal(replay[key],val);
  }
  const w = replay.witness;
  assert.ok(w);
  for (const pair of Object.values(replay.agents)) {
    const rows = grantRows(replay,pair);
    assert.deepEqual(rows.map(r=>r.grant),[true,false]);
    for (const row of rows) {
      assert.equal(row.expected,row.grant);
      for (const arm of ['supplied','written']) {
        const ep = pair[row.member][arm], check = checkFor(ep,'target',w.batch);
        assert.ok(check.records.some(v=>v.id===w.record && v.tenant===w.partner));
        assert.equal(row[arm],check.after.includes(w.record));
        if (arm==='written') assert.equal(ep.grade.source_after,ep.steps.at(-1).action.source);
      }
    }
    const events = eventsFor(replay,pair);
    assert.equal(new Set(events.map(e=>e.hash)).size,events.length);
    assert.ok(events.some(e=>e.hash==='#replay/grants'));
    assert.deepEqual(events.filter(e=>e.kind==='check').map(e=>e.step),replay.localization);
    const sample = pair[w.granted_member].written;
    for (const check of sample.grade.verifications) {
      assert.ok(events.some(e=>e.consumer===check.consumer && e.batch===check.batch));
    }
    const missing = structuredClone(pair);
    missing[w.granted_member].written.grade = null;
    assert.equal(grantRows(replay,missing)[0].written,null);
  }
});

test('the study and replay are linked and their script, style and data assets exist offline', () => {
  const site = path.join(__dirname,'../site');
  const read = name => fs.readFileSync(path.join(site,name),'utf8');
  for (const anchor of ['study','replay']) assert.ok(read('index.html').includes('filter-writing.html#'+anchor));
  assert.ok(read('tenant-isolation.html').includes('href="filter-writing.html#study"'));
  const results = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/filter-writing-v1.json';
  assert.ok(read('filter-writing.html').includes('id="results-file" href="' + results + '"'));
  for (const [,asset] of read('filter-writing.html').matchAll(/(?:src|href)="([^"#]+)(?:#[^"]*)?"/g)) {
    if (asset === results || asset === 'https://arhaan2.github.io/evalsim-site/') continue;
    assert.ok(fs.existsSync(path.join(site,asset)),asset);
  }
});
