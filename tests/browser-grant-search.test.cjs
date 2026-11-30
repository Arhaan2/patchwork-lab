const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const {current, eventsFor, link} = require('../site/unnamed-grant.js');
const root = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

for (const [slug, globalName, armNames] of [
  ['grant-choice', 'GRANT_CHOICE_STUDY', ['halving', 'manifest', 'learned']],
  ['grant-scale', 'GRANT_SCALE_STUDY', ['unnamed', 'named', 'manifest', 'learned']]
]) {
  test(slug + ' links to both agents, every recorded search and its frozen source repair', () => {
    const ctx = {window: {}};
    vm.runInNewContext(read('site/' + slug + '-data.js'), ctx);
    vm.runInNewContext(read('site/grant-search.js'), ctx);
    const view = ctx.window.GRANT_SEARCH_VIEW;
    assert.equal(view.data, ctx.window[globalName]);
    const {summary, replay} = JSON.parse(JSON.stringify(view.data));
    assert.deepEqual(summary, JSON.parse(read('benchmarks/' + slug + '-v1.json')).summary);
    assert.deepEqual(replay, JSON.parse(read('benchmarks/' + slug + '-replay.json')));
    assert.equal(summary.pairs, 64);
    assert.equal(summary.repair_budget, 24);
    for (const [agent, arms] of Object.entries(replay.episodes)) {
      assert.deepEqual(Object.keys(arms).sort(), armNames.slice().sort());
      for (const [arm, ep] of Object.entries(arms)) {
        const events = eventsFor(ep);
        assert.equal(events.filter(e => e.id === 'manifest').length, ep.manifest_reads ? 1 : 0);
        assert.equal(events.filter(e => e.group).length, ep.group_checks);
        assert.equal(ep.group_steps.reduce((sum, step) => sum + step.checked, 0), ep.endpoint_executions);
        for (const step of ep.group_steps) {
          if (step.members) {
            assert.equal(step.members.length, step.checked);
            assert.equal(new Set(step.members).size, step.checked);
          }
        }
        for (const event of events) {
          const s = current(replay, link(agent, arm, event.id));
          assert.equal(s.events[s.index].id, event.id);
          assert.equal(s.ep, ep);
        }
        assert.ok(ep.grade.checks.healthy_endpoints.total >= summary.endpoints - 1);
      }
    }
    const start = current(replay, '#replay');
    if (replay.reason === 'first_group_difference') assert.equal(start.events[start.index].id, 'group-' + replay.group_number);
    const html = read('site/' + slug + '.html');
    for (const score of Object.values(summary.agents)) {
      const saving = Math.round(100 * (1 - score.learned.endpoint_executions / score.manifest.endpoint_executions));
      assert.ok(html.includes(saving + '% fewer endpoint calls'));
      assert.equal(score.learned.pairs, summary.pairs);
    }
    assert.ok(html.includes('https://arhaan2.github.io/patchwork-lab/' + slug + '.html'));
    assert.ok(html.includes('property="og:image"'));
    for (const arm of armNames) assert.ok(html.includes('value="' + arm + '"'));
    for (const [, ref] of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
      if (ref[0] !== '#' && !ref.startsWith('https://')) assert.ok(fs.existsSync(path.join(root, 'site', ref)), ref);
    }
  });
}
