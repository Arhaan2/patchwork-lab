const test = require("node:test");
const assert = require("node:assert/strict");
const {describeFrame} = require("../site/trace-ui.js");

global.window = global;
require("../site/trace-data.js");
require("../site/trace-policy.js");

test("the published replay shows the distinct owner and source choices of each real submission", () => {
  for (const episode of window.PATCHWORK_TRACE.replays) {
    const [owner, edit, verdict] = episode.frames.slice(-3);
    const grade = episode.trace.at(-1).observation.data;
    assert.equal(describeFrame(owner).title, grade.scope === "local" ? "Local override" : "Shared policy");
    assert.equal(describeFrame(edit).title, grade.edit === "bound" ? "Correct the bound" : "Correct the threshold");
    assert.deepEqual(describeFrame(edit).code.map(x => x[1]), [grade.source_before, grade.source_after]);
    assert.equal(describeFrame(verdict).title, "Repair verified");
    for (const decision of [owner, edit]) {
      assert.ok(decision.evidence.length);
      assert.ok(decision.evidence.every(ref => grade.evidence.includes(ref)));
    }
  }
});

test("an untrained visitor sees the recorded rejection and its error diagnostics", () => {
  for (const episode of window.TraceStudy.replay(window.TraceStudy.create())) {
    const verdict = episode.frames.at(-1);
    const view = describeFrame(verdict);
    const grade = episode.trace.at(-1).observation.data;
    const values = Object.fromEntries(view.rows);
    assert.equal(view.title, grade.passed ? "Repair verified" : "Repair rejected");
    assert.equal(values["Owner decision"], grade.scope_correct ? "Correct" : "Incorrect");
    assert.equal(values["Source edit"], grade.edit_correct ? "Correct" : "Incorrect");
    assert.equal(values["Evidence chain"], "Incomplete");
    assert.equal(view.code[1][1], grade.source_after);
  }
});
