const test = require('node:test');
const assert = require('node:assert/strict');
global.window = global;
require('../site/profile-lookup.js');
require('../site/profile-data.js');
require('../site/profile-policy.js');
const {compare, lookupNote} = require('../site/revision-ui.js');
const {snapshot} = require('../site/registry-map.js');

function verifyFrames(pair) {
  const {paths, first, evidence} = compare(pair);
  for (let frame = 0; frame < 10; frame++) {
    const {stops, lookups} = snapshot(pair, frame);
    assert.equal(lookups.length, frame < 6 ? 0 : 2);
    assert.ok(stops.filter(s => !s.reached).every(s => !s.record && !s.rule));
    for (const [i, member] of pair.members.entries()) {
      const lane = i ? 'b' : 'a';
      const seen = stops.filter(s => s.members.includes(lane) && s.reached);
      assert.deepEqual(seen.slice(1, Math.min(frame + 1, 8)).map(s => s.record), member.route.slice(0, frame));
      if (frame < 6) continue;
      const {export_profile: profile} = member.trace[0].observation.data;
      const handler = member.trace[5].observation.data;
      const fields = handler.profile_fields.filter(row => row.profile === profile).map(row => row.field);
      const expected = fields.includes('retention') ? profile : 'default';
      const chosen = frame === 6 ? null : handler.links.find(link => link.component === member.route[6]).key;
      assert.deepEqual(lookups[i], {manifest: member.route[0], handler: member.route[5], profile, fields, expected, chosen});
      if (frame === 6 || frame === 7) assert.deepEqual(paths[i][frame].lookup, lookups[i]);
      if (frame === 6) assert.ok(!seen.at(-1).rule);
      if (frame >= 7) assert.equal(seen[7].rule, chosen);
      if (frame === 9) assert.equal(seen[9].label, member.trace.at(-1).observation.data.passed ? 'Verified' : 'Rejected');
    }
  }
  const difference = pair.members[0].route.findIndex((id, i) => id !== pair.members[1].route[i]);
  assert.equal(first, difference < 0 ? -1 : difference + 1);
  return {paths, first, evidence};
}

test('the published pair reads different fields at six and selects different rule records at seven', () => {
  const pair = PATCHWORK_PROFILE.replay;
  const {paths, first, evidence} = verifyFrames(pair);
  assert.equal(evidence, 6);
  assert.equal(first, 7);
  assert.equal(paths[0][6].selected, paths[1][6].selected);
  const seventh = paths.map(path => path[7]);
  assert.deepEqual(new Set(seventh.map(s => s.lookup.chosen)), new Set([seventh[0].lookup.profile, 'default']));
  assert.ok(seventh.every(s => s.lookup.chosen === s.lookup.expected));
  assert.match(lookupNote(paths.map(path => path[6]), true, false), /First different evidence/);
  const explanation = lookupNote(seventh, false, true);
  assert.ok(explanation.includes(seventh[0].lookup.profile + '.retention'));
  assert.match(explanation, /First different choice.*agent opened/);
});

test('the map and explanation use the frozen visitor’s actual observations and actions', () => {
  for (const count of [0, 16, PATCHWORK_PROFILE.config.train_episodes]) {
    const model = ProfileStudy.create();
    ProfileStudy.train(model, count);
    verifyFrames(ProfileStudy.replay(model));
  }
});

test('a partial investigator can open the default even after reading a matching profile field', () => {
  const model = ProfileStudy.create();
  ProfileStudy.train(model, 3);
  const {paths} = verifyFrames(ProfileStudy.replay(model));
  const sources = paths.map(path => path[7]);
  for (const frame of sources) {
    assert.equal(frame.lookup.expected, frame.lookup.profile);
    assert.equal(frame.lookup.chosen, 'default');
  }
  assert.match(lookupNote(sources, false, false), /agent opened the same handler default/);
});
