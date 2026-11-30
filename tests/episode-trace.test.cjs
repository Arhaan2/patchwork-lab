const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const {join} = require('node:path');
const describe = require('../site/episode-trace.js');

const context = {window: {}};
runInNewContext(readFileSync(join(__dirname, '../site/replay.js'), 'utf8'), context);
const {frames} = context.window.PATCHWORK_REPLAY;

test('each decision describes only the evidence available by that frame', () => {
  for (const [index, frame] of frames.entries()) {
    const rows = describe(frames.slice(0, index + 1), index);
    assert.equal(rows.length, 3);
    assert.ok(rows.every(row => typeof row === 'string' && row && !row.includes('undefined')));
    if (frame.kind === 'inspect') {
      assert.ok(rows[0].includes(frame.data.component));
      if (frame.data.parent) assert.ok(rows[1].includes(frame.data.parent));
    }
    if (index < frames.length - 1) assert.ok(!rows.join(' ').includes('178'));
    if (frame.kind === 'patch') assert.ok(rows[2].includes(frame.data.evidence.length + ' ownership records'));
  }
});

test('a passing preview leaves the grader pending and a failed verdict stays failed', () => {
  const preview = frames.findIndex(frame => Object.hasOwn(frame.data, 'fixture') && frame.kind === 'verify');
  assert.match(describe(frames, preview)[2], /fixture passed.*pending/);
  const event = {...frames.at(-1), data:{passed:false,checks:4,failures:1,reason:'A preservation check failed.'}};
  const result = describe([frames[0], event], 1);
  assert.equal(result[1], 'The grader rejected the repair.');
  assert.match(result[2], /4 checks, 1 failure/);
});
