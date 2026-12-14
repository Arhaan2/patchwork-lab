const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const site = path.join(__dirname, '..', 'site');
const read = name => readFileSync(path.join(site, name), 'utf8');

test('the directory links to all standalone studies and both local workbenches', () => {
  const index = read('index.html');
  const directory = index.match(/<div id="directory">([\s\S]+?)<a class="scope-link"/)[1];
  const studies = [...directory.matchAll(/<li><a href="([^"]+)"/g)].map(match => match[1]);
  assert.equal(new Set(studies).size, 27);
  for (const name of readdirSync(site).filter(file => file.endsWith('.html'))) {
    if (name === 'index.html' || name === 'repair-preview.html') continue;
    assert.ok(studies.some(url => url.split(/[?#]/)[0] === name), name);
  }
  for (const link of ['#training', '#investigation']) assert.ok(studies.includes(link));
  assert.ok(index.includes('>27 studies '));
});

// These figures are static so readers without script access can still compare
// results. Derive every expected value from the same data as the replay.
function comparison(slug, values) {
  test(slug + ' overview agrees with the recorded measurements', () => {
    const file = read(slug + '-data.js');
    const data = JSON.parse(file.slice(file.indexOf('{'), file.lastIndexOf('}') + 1));
    const html = read(slug + '.html');
    const rows = [...html.matchAll(/<dd>([\d,.]+)<meter aria-hidden="true" value="([\d.]+)" max="(\d+)"/g)];
    const measured = rows.map(([, text, value, max]) => {
      assert.equal(Number(text.replaceAll(',', '')), Number(value));
      assert.ok(Number(value) <= Number(max));
      return Number(value);
    });
    assert.deepEqual(measured, values(data));
  });
}

function bothAgents(agents, measure) {
  const reference = measure(agents.frozen);
  assert.deepEqual(measure(agents.fresh), reference);
  return reference;
}
const rounded = value => Number(value.toFixed(2));
const depth = histogram => [histogram[9], histogram[10]];
const checks = (locators, names) => names.map(name => locators[name].checks);

for (const [name, full] of [['grant-choice', 'halving'], ['grant-scale', 'unnamed']]) {
  comparison(name, ({summary}) => bothAgents(summary.agents, agent =>
    [full, 'manifest', 'learned'].map(arm => rounded(agent[arm].endpoint_executions / (summary.pairs * 2)))));
}
comparison('grant-source', ({summary}) => bothAgents(summary.agents,
  a => [rounded(a.blind.mean_actions), rounded(a.hinted.mean_actions)]));
comparison('unnamed-grant', ({summary}) => bothAgents(summary.agents, a => depth(a.unnamed.group_check_distribution)));
comparison('filter-writing', ({scores}) => bothAgents(scores.agents,
  a => [a.supplied.target.partner_kept, a.written.target.partner_kept]));
comparison('tenant-isolation', ({scores}) => bothAgents(scores.agents, a => [a.foreign_before, a.foreign_after]));
comparison('source-patch', ({scores}) => bothAgents(scores.agents, a => [a.numeric.pairs, a.source.pairs]));
comparison('governing', ({scores}) => bothAgents(scores.governing.agents, a => [a.baseline.cited, a.updated.cited]));
comparison('factor', ({scores}) => bothAgents(scores.mixed.agents,
  a => [a.baseline.pairs, a.masked.pairs, a.updated.pairs]));
comparison('edit', ({scores}) => bothAgents(scores.domains.telemetry.agents,
  a => [a.baseline.pairs, a.updated.pairs]));
comparison('transfer', ({scores}) => [scores.agents.frozen.pairs, scores.agents.fresh.pairs, scores.control.pairs]);
comparison('two-clue', ({scores}) => checks(scores.locators, ['one', 'two']));
for (const name of ['membership', 'membership-scale']) {
  comparison(name, ({scores}) => checks(scores.locators, ['halving', 'guarded', 'guided']));
}
comparison('budget', ({scores}) => checks(scores.fresh.locators, ['halving', 'guarded']));
comparison('budget-scale', ({scores}) => checks(scores.locators, ['halving', 'guarded']));
comparison('group-choice', ({scores}) => [scores.locators.trained.located, scores.locators.halving.located]);
comparison('localization', ({scores}) => depth(scores.group_checks_histogram));
comparison('scale', data => [data.test.policies.frozen.both_repaired, data.test.policies.fresh.both_repaired]);
