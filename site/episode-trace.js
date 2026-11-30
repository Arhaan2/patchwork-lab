"use strict";

// Explain the selected observation using only the trace prefix available at that event.
function describeEpisode(frames, index) {
  const {kind, data, detail, label} = frames[index];
  const report = frames[0].data;
  const earlier = frames.slice(0, index);
  const opened = earlier.filter(frame => frame.kind === "inspect");
  const value = input => typeof input === "string" ? input : JSON.stringify(input);
  const result = input => report.family === "retention" && typeof input === "number"
    ? input + (input === 1 ? " day" : " days") : value(input);
  const subject = data.component || detail;
  const pending = "Regression checks are pending.";

  if (kind === "report") {
    return [
      `Investigate the failing check on ${report.component}.`,
      `The fixture returned ${result(data.actual)}. The contract requires ${result(data.expected)}.`,
      `The recorded ${report.family} contract flagged the mismatch.`,
    ];
  }
  if (kind === "inspect") {
    const from = opened.at(-1)?.data;
    const link = from?.parent === subject && data.children?.includes(from.component);
    const source = typeof data.source === "string";
    const found = source ? "The policy source is now visible." : `The parent record is ${data.parent}.`;
    const receipt = link ? `Both records confirm the link from ${from.component}.`
      : subject === report.component ? "The component matches the failed report."
      : "The inspection returned this component record.";
    return [
      `Open ${subject}.`,
      `Ownership record ${opened.length + 1}. ${found}`,
      receipt + (source ? " The repair is still untested." : ""),
    ];
  }
  if (kind === "patch") {
    const old = opened.findLast(frame => frame.data.component === detail && frame.data.source);
    const bound = source => source?.match(/return\s+(min|max)\(/)?.[1];
    const before = bound(old?.data.source), after = bound(data.source);
    const changed = before && after && before !== after ? `The bound changes from ${before} to ${after}.`
      : "The submitted source is recorded below.";
    const cited = Array.isArray(data.evidence) ? data.evidence.length : 0;
    return [
      `Submit the edit to ${detail}.`, changed,
      `${cited} ownership records cited. ${pending}`,
    ];
  }
  if (kind === "verify" && Object.hasOwn(data, "checks")) {
    return [
      "Run the grader on the submitted repair.",
      data.passed ? "The grader accepted the repair." : "The grader rejected the repair.",
      `${data.checks} checks, ${data.failures} ${data.failures === 1 ? "failure" : "failures"}. ${data.reason || ""}`.trim(),
    ];
  }
  if (kind === "verify" && Object.hasOwn(data, "actual")) {
    return [
      "Preview the proposed edit on the reported fixture.",
      `The original report returned ${result(report.actual)}. The preview returned ${result(data.actual)}.`,
      `Expected ${result(data.expected)}. The fixture ${data.passed ? "passed" : "failed"}. ${pending}`,
    ];
  }
  return [label, detail || "See the recorded event evidence.", "No grader verdict at this event."];
}

if (typeof module !== "undefined" && module.exports) module.exports = describeEpisode;
if (typeof window !== "undefined") {
  window.PatchworkDecision = {
    describeEpisode,
    rows(values) {
      return ["Decision", "What changed", "Check"].map((name, i) => {
        const row = document.createElement("div");
        const label = document.createElement("dt");
        const content = document.createElement("dd");
        label.textContent = name;
        content.textContent = values[i];
        row.append(label, content);
        return row;
      });
    }
  };
}
