const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {readRepair} = require('../site/repair-preview.js');

const bundle = { window: {} };
vm.runInNewContext(readFileSync(path.join(__dirname, '../site/replay.js'), 'utf8'), bundle);
const recording = bundle.window.PATCHWORK_REPLAY;

test('the visual follows the actual ownership trail and distinguishes preview, patch and verdict', () => {
  const {inspections, moments, stops} = readRepair(recording);
  assert.equal(moments.length, recording.frames.length);
  assert.equal(moments[0].actual, recording.frames[0].data.actual);
  assert.equal(moments[0].traced, 0);
  inspections.forEach((event, i) => {
    const step = moments[recording.frames.indexOf(event)];
    assert.equal(step.traced, i + 1);
    assert.ok(step.description.includes(event.data.component));
    if (i > 0) assert.equal(inspections[i - 1].data.parent, event.data.component);
  });
  const edited = recording.frames.findIndex(frame => frame.kind === 'patch');
  const preview = recording.frames.findIndex(frame => frame.kind === 'verify' && frame.data.fixture);
  assert.deepEqual(stops, [0, recording.frames.indexOf(inspections.at(-1)), edited, moments.length - 1]);
  assert.equal(moments[preview].resultLabel, 'Preview result');
  assert.equal(moments[preview].actual, recording.frames[preview].data.actual);
  assert.equal(moments[preview].policyLabel, 'Policy · max');
  assert.equal(moments[edited].policyLabel, 'Policy · min');
  assert.equal(moments[edited].resultLabel, 'Preview result');
  assert.equal(moments.at(-1).resultLabel, 'Verified result');
  assert.equal(moments.at(-1).traced, inspections.length);
  const final = recording.frames.at(-1).data;
  assert.ok(moments.at(-1).description.includes(final.checks + ' contract and preservation checks'));
  assert.ok(moments.at(-1).description.includes(final.failures + ' failed'));
});

test('fixture results and verdict copy come from the recording', () => {
  const variation = structuredClone(recording);
  const inspected = variation.frames.find(frame => frame.data.contract);
  const preview = variation.frames.find(frame => frame.kind === 'verify' && frame.data.fixture);
  inspected.data.contract.parameter = 7;
  variation.frames[0].data.actual = 7;
  preview.data.actual = 3;
  preview.data.passed = false;
  Object.assign(variation.frames.at(-1).data, {checks: 93, failures: 1, passed: false});
  const {moments, stops} = readRepair(variation);
  assert.equal(moments[0].actual, 7);
  assert.match(moments[stops[1]].description, /7 days a floor/);
  assert.equal(moments[stops[2]].actual, 3);
  assert.equal(moments.at(-1).correct, false);
  assert.equal(moments.at(-1).resultLabel, 'Preview result');
  assert.match(moments.at(-1).description, /93 contract and preservation checks ran\. 1 failed/);
});
