const test = require('node:test');
const assert = require('node:assert/strict');
global.window = global;
require('../site/profile-lookup.js');
require('../site/consumer-contract.js');
require('../site/consumer-data.js');
require('../site/consumer-policy.js');
const {compare, contractNote} = require('../site/revision-ui.js');
const {snapshot} = require('../site/registry-map.js');

function checkReplay(pair) {
  const {paths, first, evidence} = compare(pair);
  for (let i = 0; i < 11; i++) {
    const {stops, contracts} = snapshot(pair, i);
    assert.equal(contracts.length, i < 8 ? 0 : 2);
    assert.ok(stops.filter(s => !s.reached).every(s => !s.record && !s.scope));
    for (const [lane, member] of pair.members.entries()) {
      const seen = stops.filter(s => s.members.includes(member.member) && s.reached);
      assert.deepEqual(seen.slice(1, 9).map(s => s.record), member.route.slice(0, i));
      if (i < 8) continue;
      const rule = member.trace[6].observation.data;
      const consumer = member.trace[7].observation.data;
      const submission = member.trace[8];
      const binding = member.trace[3].observation.data;
      const scope = Object.keys(binding.candidates).find(key => binding.candidates[key] === submission.action.component);
      const expected = {
        rule: rule.component, record: consumer.component, consumer: consumer.consumer,
        inherits: consumer.effective_rule === rule.component, target: member.initial.data.expected,
        request: consumer.requested_days, expected: consumer.expected, scope: i >= 9 ? scope : null
      };
      assert.deepEqual(contracts[lane], expected);
      if (i < 10) assert.deepEqual(paths[lane][i].contract, expected);
      if (i >= 9) {
        assert.equal(seen[9].scope, scope);
        assert.equal(seen[9].record, submission.action.component);
        assert.equal(paths[lane][9].code[0][1], rule.source);
      }
      if (i === 10) assert.equal(seen[10].label, submission.observation.data.passed ? 'Verified' : 'Rejected');
    }
  }
  return {paths, first, evidence};
}

test('published investigators inspect the same eight records, then fork at the patch', () => {
  const pair = PATCHWORK_CONSUMER.replay;
  const {paths, first, evidence} = checkReplay(pair);
  assert.equal(evidence, 8);
  assert.equal(first, 9);
  assert.deepEqual(pair.members[0].route, pair.members[1].route);
  assert.ok(snapshot(pair, 8).stops.every(s => s.members === 'ab'));
  const contracts = paths.map(path => path[8].contract);
  assert.ok(contracts.every(c => c.inherits && c.scope === null));
  assert.notEqual(contracts[0].expected, contracts[1].expected);
  const patch = paths.map(path => path[9]);
  for (const {contract} of patch) assert.equal(contract.scope, contract.expected === contract.target ? 'shared' : 'local');
  assert.match(contractNote(patch, false), /agent submitted/);
});

test('visitor comparison and fork use the submitted patch and inspected consumer', () => {
  for (const episodes of [0, 1, 3, 16, 128, PATCHWORK_CONSUMER.config.train_episodes]) {
    const model = ConsumerStudy.create();
    ConsumerStudy.train(model, episodes);
    const pair = ConsumerStudy.replay(model);
    const {paths, first} = checkReplay(pair);
    const patch = paths.map(path => path[9]);
    const split = patch[0].raw.action.component !== patch[1].raw.action.component ||
      patch[0].raw.action.edit !== patch[1].raw.action.edit;
    assert.equal(first, split ? 9 : -1);
    const rendered = snapshot(pair, 9).stops.filter(s => s.frame === 9);
    assert.equal(rendered.length, split ? 2 : 1);
    if (!episodes) assert.match(contractNote(patch, false), /in both systems/);
    if (episodes === 1) {
      assert.ok(patch.every(f => !f.contract.inherits));
      assert.match(contractNote(patch, false), /consumer has its own override/);
    }
  }
});
