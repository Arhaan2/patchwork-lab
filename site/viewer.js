"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  if (new URLSearchParams(location.search).get("view") === "replay") {
    document.documentElement.dataset.view = "replay";
    document.title = "EvalSim Patchwork Lab · Episode replay";
    const sectionHeading = byId("replay-heading");
    const pageHeading = document.createElement("h1");
    pageHeading.id = sectionHeading.id;
    pageHeading.textContent = sectionHeading.textContent;
    sectionHeading.replaceWith(pageHeading);
    const pane = document.querySelector(".reader-main");
    pane.tabIndex = 0;
    pane.setAttribute("role", "region");
    pane.setAttribute("aria-labelledby", "event-title");
  }
  const replay = window.PATCHWORK_REPLAY;
  if (!replay || !Array.isArray(replay.frames) || !replay.frames.length) {
    byId("error").hidden = false;
    return;
  }

  const { frames } = replay;
  const eventList = byId("events");
  const picker = byId("pick");
  const previous = byId("prev");
  const next = byId("next");
  const stageNames = {
    report: "Check report",
    inspect: "Source inspection",
    patch: "Patch submission",
    verify: "Verification",
  };
  const play = byId("episode-play");
  const track = byId("episode-track");
  const markers = frames.map(() => {
    const mark = document.createElement("i");
    track.append(mark);
    return mark;
  });
  let current = 0;
  let timer = null;

  function stopPlayback() {
    clearInterval(timer);
    timer = null;
    play.textContent = current === frames.length - 1 ? "Replay again" : "Play replay";
  }
  const number = (value) => typeof value === "number" ? value.toLocaleString("en-US") : (value ?? "—");

  function label(key) {
    const words = key.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  function display(value) {
    if (typeof value === "string") return value;
    return JSON.stringify(value, null, 2) ?? "—";
  }

  function element(tag, content = "", className = "") {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== "") node.textContent = content;
    return node;
  }

  function block(title, value) {
    const container = element("div", "", "evidence-block");
    container.append(element("h3", title), element("pre", display(value)));
    return container;
  }

  function showEvidence(frame) {
    const data = frame.data;
    const target = byId("evidence");
    target.replaceChildren();
    if (data == null || typeof data !== "object" || !Object.keys(data).length) return;
    const fields = element("dl", "", "data-list");
    function field(name, value) {
      fields.append(element("dt", name), element("dd", display(value)));
    }
    if (Object.hasOwn(data, "actual") && Object.hasOwn(data, "expected")) {
      const pair = element("div", "", "comparison");
      pair.classList.toggle("matched", data.passed === true);
      pair.append(block("Observed", data.actual), block("Expected", data.expected));
      target.append(pair);
    }
    for (const [key, value] of Object.entries(data.fixture || {})) field(label(key), value);
    if (data.contract?.description) field("Policy contract", data.contract.description);
    if (frame.kind === "inspect" && !data.source && data.parent) {
      field("Inherits policy from", data.parent);
    }
    if (Object.hasOwn(data, "checks")) field("Regression checks", data.checks);
    if (Object.hasOwn(data, "failures")) field("Failures", data.failures);
    if (data.reason) field("Verdict", data.reason);
    if (typeof data.source === "string") {
      if (frame.kind === "patch") {
        const original = frames.slice(0, current).findLast((earlier) =>
          earlier.kind === "inspect" && earlier.data?.component === frame.detail && earlier.data?.source
        );
        if (original) target.append(block("Previous source", original.data.source));
      }
      target.append(block(frame.kind === "patch" ? "Submitted source" : "Policy source", data.source));
    }
    if (Array.isArray(data.evidence)) {
      const trail = element("ol", "", "lineage");
      for (const component of data.evidence) trail.append(element("li", component));
      target.append(element("h3", "Cited ownership chain", "trail-heading"), trail);
    }
    if (fields.childElementCount) target.append(fields);
    const record = element("details");
    record.append(element("summary", "View recorded data"), element("pre", display(data)));
    target.append(record);
  }

  function selectFrame(index, announce = true) {
    current = Math.max(0, Math.min(index, frames.length - 1));
    const frame = frames[current];
    const items = eventList.querySelectorAll("button");
    for (const [i, item] of items.entries()) {
      if (i === current) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
      item.tabIndex = i === current ? 0 : -1;
    }
    picker.value = String(current);
    markers.forEach((mark, i) => {
      mark.classList.toggle("visited", i < current);
      mark.classList.toggle("here", i === current);
    });
    const position = "Event " + (current + 1) + " of " + frames.length;
    byId("position").textContent = position;
    byId("kind").textContent = stageNames[frame.kind] || label(frame.kind || "event");
    byId("kind-mark").dataset.kind = frame.kind || "event";
    byId("event-title").textContent = frame.label;
    byId("detail").textContent = frame.detail || "";
    const rows = window.PatchworkDecision.describeEpisode(frames, current);
    byId("episode-decision").replaceChildren(...window.PatchworkDecision.rows(rows));
    const verdict = frame.kind === "verify" && Object.hasOwn(frame.data, "checks");
    byId("outcome").hidden = !verdict;
    if (verdict) byId("outcome").textContent = frame.data.passed ? "Repair verified" : "Repair rejected";
    byId("episode-evidence").open = false;
    showEvidence(frame);
    document.querySelector(".reader-main").scrollTop = 0;
    previous.disabled = current === 0;
    next.disabled = current === frames.length - 1;
    if (timer === null) play.textContent = next.disabled ? "Replay again" : "Play replay";
    if (announce) byId("announcement").textContent = position + ". " + rows.join(" ");
  }

  for (const [index, frame] of frames.entries()) {
    const item = element("li");
    const button = element("button");
    const title = element("span", frame.label);
    const subject = frame.kind === "inspect" ? frame.data?.component : "";
    if (subject) title.append(element("small", subject));
    button.append(title);
    button.type = "button";
    const name = subject ? frame.label + " · " + subject : frame.label;
    button.setAttribute("aria-label", "Event " + (index + 1) + ". " + name);
    button.addEventListener("click", () => { stopPlayback(); selectFrame(index); });
    item.append(button);
    eventList.append(item);
    const option = element("option", (index + 1) + ". " + name);
    option.value = String(index);
    picker.append(option);
  }

  eventList.addEventListener("keydown", (event) => {
    const destinations = {
      ArrowDown: current + 1,
      ArrowUp: current - 1,
      Home: 0,
      End: frames.length - 1,
    };
    if (!Object.hasOwn(destinations, event.key)) return;
    event.preventDefault();
    stopPlayback();
    selectFrame(destinations[event.key]);
    eventList.querySelector('[aria-current="step"]').focus();
  });

  picker.addEventListener("change", () => { stopPlayback(); selectFrame(Number(picker.value)); });
  play.addEventListener("click", () => {
    if (timer !== null) { stopPlayback(); return; }
    if (current === frames.length - 1) selectFrame(0);
    play.textContent = "Pause replay";
    timer = setInterval(() => {
      selectFrame(current + 1);
      if (current === frames.length - 1) stopPlayback();
    }, 4200);
  });
  byId("episode-evidence").addEventListener("toggle", event => {
    if (event.currentTarget.open) stopPlayback();
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopPlayback(); });
  window.addEventListener("pagehide", stopPlayback);
  previous.addEventListener("click", () => {
    stopPlayback();
    selectFrame(current - 1);
    if (previous.disabled && !next.disabled) next.focus({ preventScroll: true });
  });
  next.addEventListener("click", () => {
    stopPlayback();
    selectFrame(current + 1);
    if (next.disabled && !previous.disabled) previous.focus({ preventScroll: true });
  });

  byId("seed").textContent = number(replay.seed);
  byId("leaves").textContent = number(replay.leaves);
  byId("depth").textContent = number(replay.depth);
  byId("count").textContent = number(frames.length);
  if (Number.isSafeInteger(replay.seed)) {
    const args = ["--seed", replay.seed];
    if (Number.isSafeInteger(replay.depth) && replay.depth !== 8) args.push("--depth", replay.depth);
    if (Number.isSafeInteger(replay.leaves) && replay.leaves !== 1000) args.push("--leaves", replay.leaves);
    if (Number.isSafeInteger(replay.budget) && replay.budget !== 24) args.push("--budget", replay.budget);
    byId("command").textContent = "python3.12 -m patchwork_lab demo " + args.join(" ");
  }
  const params = new URLSearchParams(location.search);
  const eventNumber = Number(params.get("event"));
  const linkedEvent = params.get("view") === "replay" && Number.isInteger(eventNumber)
    && eventNumber >= 1 && eventNumber <= frames.length ? eventNumber - 1 : 0;
  selectFrame(linkedEvent, false);
  byId("viewer").hidden = false;
})();
