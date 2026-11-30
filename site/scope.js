"use strict";

(() => {
  function describeFrame(episode, index) {
    const frame = episode.frames[index];
    const record = index === 0 ? episode.initial : episode.trace[index - 1];
    const observation = index === 0 ? record.data : record.observation.data;
    let title = frame.title;
    let detail = frame.body;
    if (frame.kind === "report") {
      title = frame.actual + " days retained";
      detail = "The fixture requested " + observation.fixture.requested_days + " days. The reported component must cap retention at " + frame.expected + " days.";
    } else if (frame.kind === "inspection" && observation.kind === "inherited") {
      title = "Sibling contract · " + frame.expected + " days";
      detail = "The agent inspected a sibling that inherits the shared rule. Its current cap is " + frame.actual + " days.";
    } else if (frame.kind === "submission") {
      title = frame.scope === "shared" ? "Fix the shared policy" : "Add a local override";
      const evidence = episode.trace.slice(0, index - 1).findLast((step) => step.observation.data.kind === "inherited");
      if (evidence && observation.passed) {
        const cap = evidence.observation.data.expected;
        detail = frame.scope === "shared"
          ? "The failing component and its sibling both require a " + cap + "-day cap. Editing their shared policy fixes both."
          : "The sibling already meets its " + cap + "-day contract. A local override fixes the reported component and preserves the sibling’s cap.";
      }
    }
    return {title, detail, record, observation};
  }
  if (typeof module !== "undefined" && module.exports) module.exports = {describeFrame};
  if (typeof document === "undefined") return;

  const id = (name) => document.getElementById(name);
  const sections = ["investigation", "scope-replay"];
  const mode = new URLSearchParams(location.search).get("view");
  const compact = mode === "lab" || mode === "replay";
  const original = mode === "replay" ? "episode" : "training";
  const originalTitle = mode === "replay" ? "episode replay" : "training lab";
  let onReplayRoute;

  function route(event) {
    const sessionReplay = location.hash === "#my-scope-replay";
    const destination = sessionReplay ? "scope-replay" : location.hash.slice(1);
    const inScope = sections.includes(destination);
    if (compact && inScope) {
      document.documentElement.dataset.scope = destination;
    } else {
      delete document.documentElement.dataset.scope;
    }
    const target = compact && !inScope ? original : inScope ? destination : "investigation";
    const titles = {investigation: "repair scope", "scope-replay": "paired episode replay"};
    id("skip-lab").href = "#" + target;
    id("skip-lab").textContent = "Skip to " + (titles[target] || originalTitle);
    if (destination === "scope-replay") onReplayRoute?.(sessionReplay);
    if (compact) {
      document.title = "EvalSim Patchwork Lab · " + (inScope ? titles[target] : originalTitle)
        .replace(/^./, (letter) => letter.toUpperCase());
      if (event) {
        id(target).focus({preventScroll: true});
        window.scrollTo(0, 0);
      }
    } else if (event && sessionReplay) {
      id("scope-replay").focus({preventScroll: true});
      id("scope-replay").scrollIntoView();
    }
  }
  if (compact) {
    for (const link of document.querySelectorAll(".scope-return")) {
      link.href = "#" + original;
      link.textContent = mode === "replay" ? "Return to the source-edit replay" : "Return to source-edit training";
    }
  }
  route();
  window.addEventListener("hashchange", route);

  const data = window.PATCHWORK_SCOPE;
  const api = window.ScopeStudy;
  if (!api || !data?.train?.length || !data?.test?.length || data.replays?.length !== 2) return;

  const policyNames = {
    trained: "Your investigator",
    untrained: "Untrained",
    blind: "Sibling evidence hidden",
    shared: "Always repair shared",
    reference: "Scripted reference",
  };
  function element(tag, value, className) {
    const node = document.createElement(tag);
    if (value != null) node.textContent = String(value);
    if (className) node.className = className;
    return node;
  }
  function download(name, data) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], {type: "application/json"}));
    const link = element("a");
    link.href = url;
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function showPublished(policies) {
    const container = id("scope-published");
    container.replaceChildren();
    id("scope-published-note").textContent = "Published experiment · " + policies.trained.pairs + " held-out layouts";
    for (const [key, title] of [["trained", "Trained investigator"], ["blind", policyNames.blind], ["reference", policyNames.reference]]) {
      const {both_repaired: solved, pairs} = policies[key];
      const row = element("div");
      const track = element("div", null, "score-track");
      track.setAttribute("aria-hidden", "true");
      const bar = element("i");
      bar.style.width = 100 * solved / pairs + "%";
      track.append(bar);
      row.append(element("span", title), element("strong", solved + " / " + pairs), track);
      container.append(row);
    }
  }

  let model;
  let frozen = null;
  const train = id("scope-train");
  const test = id("scope-test");
  const batch = id("scope-batch");
  function updateSession(message) {
    const complete = model.episodes === data.train.length;
    train.disabled = Boolean(frozen) || complete;
    batch.disabled = train.disabled;
    test.disabled = Boolean(frozen);
    id("scope-reset").disabled = !frozen && model.episodes === 0;
    id("scope-progress").max = data.train.length;
    id("scope-progress").value = model.episodes;
    id("scope-count").textContent = model.episodes + " of " + data.train.length + " training episodes";
    id("scope-phase").textContent = frozen ? "Frozen" : model.episodes ? "Training" : "Ready";
    id("scope-status").textContent = message;
    id("scope-results").hidden = !frozen;
    id("scope-work").toggleAttribute("data-frozen", Boolean(frozen));
  }
  function reset() {
    model = api.create();
    frozen = null;
    batch.value = "all";
    id("scope-scores").replaceChildren();
    updateSession("The test set holds out " + data.test.length / 2 + " whole layouts, with two systems per layout.");
    onReplayRoute?.(false);
  }
  train.addEventListener("click", () => {
    const count = batch.value === "all" ? data.train.length - model.episodes : Number(batch.value);
    const before = model.episodes;
    api.train(model, count);
    updateSession("Trained on " + (model.episodes - before) + " episodes. Freeze the policy to compare its decisions.");
    if (train.disabled) test.focus({preventScroll: true});
  });
  test.addEventListener("click", () => {
    frozen = api.test(model);
    const scores = id("scope-scores");
    scores.replaceChildren();
    for (const [key, label] of Object.entries(policyNames)) {
      const policy = frozen.policies[key];
      const row = element("tr");
      const name = element("th", label);
      name.scope = "row";
      row.append(name, element("td", policy.both_repaired + " / " + policy.pairs), element("td", policy.healthy_regressions));
      scores.append(row);
    }
    const measured = frozen.policies.trained;
    id("scope-score-note").textContent = "Your investigator repaired " + measured.verified + " of " + measured.episodes +
      " systems. A sibling regression is a previously healthy sibling broken by a repair.";
    updateSession("Tested every policy on the same " + measured.pairs + " held-out pairs.");
    id("scope-alternate").hidden = false;
    id("scope-results-title").focus({preventScroll: true});
  });
  id("scope-reset").addEventListener("click", () => {
    reset();
    train.focus({preventScroll: true});
  });
  id("scope-checkpoint").addEventListener("click", () => download("patchwork-scope-policy.json", api.checkpoint(model)));
  id("scope-scorecard").addEventListener("click", () => download("patchwork-scope-scorecard.json", frozen));

  let cases = data.replays;
  let lastStage;
  const stage = id("scope-stage");
  const previous = id("scope-prev");
  const next = id("scope-next");
  const members = document.querySelectorAll("input[name=scope-member]");
  for (const option of members) {
    option.addEventListener("change", () => {
      id("scope-cases").dataset.member = option.value;
      id("scope-cases").scrollTop = 0;
    });
  }
  const kindLabels = {report: "Reported failure", inspection: "Evidence inspection", submission: "Repair decision"};
  let current = 0;
  function frameAt(episode, position) {
    if (position === lastStage) return episode.frames.at(-1);
    return position < episode.frames.length - 1 ? episode.frames[position] : null;
  }
  function showRecording(requestSession) {
    const sessionReplay = requestSession && Boolean(frozen);
    cases = sessionReplay ? api.replay(model) : data.replays;
    members[0].checked = true;
    id("scope-cases").dataset.member = members[0].value;
    lastStage = Math.max(...cases.map((episode) => episode.frames.length)) - 1;
    const provenance = sessionReplay ? "Your frozen investigator · " + model.episodes + " training episodes" : "Published investigator";
    id("scope-record-note").textContent = provenance + " · Held-out layout " + cases[0].seed +
      ". Both systems begin with the same failure. Compare the records inspected and the submitted repairs.";
    const alternate = id("scope-alternate");
    alternate.hidden = !frozen;
    alternate.href = sessionReplay ? "#scope-replay" : "#my-scope-replay";
    alternate.textContent = sessionReplay ? "View published replay" : "View my investigator";
    stage.replaceChildren();
    for (let index = 0; index <= lastStage; index++) {
      const frame = cases.map((episode) => frameAt(episode, index)).find(Boolean);
      const name = kindLabels[frame.kind] || frame.title;
      const option = element("option", (index + 1) + ". " + name);
      option.value = index;
      stage.append(option);
    }
    selectStage(0, false);
  }
  function renderEpisode(episode, member) {
    const card = element("article", null, "scope-case");
    card.append(element("h3", "System " + String.fromCharCode(65 + member)));
    const frame = frameAt(episode, current);
    if (!frame) {
      card.append(element("p", "This investigator has finished inspecting records."));
      return card;
    }
    const {title, detail, record: raw, observation} = describeFrame(episode, episode.frames.indexOf(frame));
    card.append(element("h4", title), element("p", detail));
    const fields = element("dl");
    function field(label, value) {
      if (value != null) fields.append(element("dt", label), element("dd", value));
    }
    field("Component", frame.component);
    if (frame.kind === "submission") {
      field("Target check", observation.target_passed ? "Passed" : "Failed");
      field("Repair verdict", observation.passed ? "Verified" : "Rejected");
      if (frame.siblings != null) field("Sibling contracts met", frame.siblings_passed + " / " + frame.siblings);
      if (frame.healthy_regressions != null) field("Healthy siblings preserved", (frame.healthy_siblings - frame.healthy_regressions) + " / " + frame.healthy_siblings);
    } else {
      if (frame.kind === "inspection") field("Contract", frame.expected == null ? null : frame.expected + " days");
    }
    if (fields.childElementCount) card.append(fields);
    if (frame.source) card.append(element("pre", frame.source, "scope-source"));
    const record = element("details");
    record.append(element("summary", "View recorded data"), element("pre", JSON.stringify(raw, null, 2)));
    card.append(record);
    return card;
  }
  function selectStage(index, announce) {
    current = index;
    stage.value = String(index);
    const container = id("scope-cases");
    container.replaceChildren(...cases.map(renderEpisode));
    container.scrollTop = 0;
    previous.disabled = index === 0;
    next.disabled = index === lastStage;
    const position = "Event " + (index + 1) + " of " + (lastStage + 1);
    id("scope-position").textContent = position;
    if (announce) id("announcement").textContent = position + ". " + stage.selectedOptions[0].textContent.replace(/^\d+\. /, "");
  }
  stage.addEventListener("change", () => selectStage(Number(stage.value), true));
  previous.addEventListener("click", () => {
    selectStage(current - 1, true);
    if (previous.disabled) next.focus({preventScroll: true});
  });
  next.addEventListener("click", () => {
    selectStage(current + 1, true);
    if (next.disabled) previous.focus({preventScroll: true});
  });
  if (compact) {
    const pane = id("scope-cases");
    pane.tabIndex = 0;
    pane.setAttribute("role", "region");
    pane.setAttribute("aria-label", "Paired episode observations");
  }
  if (data.published?.policies) showPublished(data.published.policies);
  reset();
  onReplayRoute = showRecording;
  showRecording(location.hash === "#my-scope-replay");
  id("scope-work").hidden = false;
  id("scope-reader").hidden = false;
  for (const notice of document.querySelectorAll(".scope-fallback")) notice.hidden = true;
})();
