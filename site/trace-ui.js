"use strict";

(() => {
  const owners = {shared: "Shared policy", local: "Local override"};
  const edits = {threshold: "Correct the threshold", bound: "Correct the bound"};
  function describeFrame(frame) {
    const raw = frame.record;
    const values = raw?.observation?.data ?? raw?.data ?? {};
    const rows = [];
    let title = frame.title;
    if (frame.kind === "report") {
      rows.push(["Expected cap", values.expected + " days"], ["Observed", values.actual + " days"]);
    } else if (frame.kind === "owner") {
      title = owners[frame.scope];
      rows.push(["Chosen owner", frame.component]);
    } else if (frame.kind === "edit") {
      title = edits[frame.edit];
      rows.push(["Edit destination", frame.component]);
    } else if (frame.kind === "verdict") {
      title = values.passed ? "Repair verified" : "Repair rejected";
      rows.push(["Owner decision", values.scope_correct ? "Correct" : "Incorrect"],
        ["Source edit", values.edit_correct ? "Correct" : "Incorrect"],
        ["Evidence chain", values.evidence_complete ? "Complete" : "Incomplete"],
        ["Target checks", values.target_passed ? "Passed" : "Failed"],
        ["Siblings passing", values.siblings_passed + " / " + values.siblings],
        ["Healthy siblings regressed", values.sibling_regressions + " / " + values.healthy_siblings]);
    } else {
      rows.push(["Inspected record", frame.component]);
      if (values.kind === "sibling") rows.push(["Sibling contract", values.expected + " days"]);
      if (values.links?.length) rows.push(["Referenced records", values.links.map(l => l.role + " · " + l.component).join("\n")]);
    }
    if (frame.evidence?.length) rows.push(["Cited records", frame.evidence.join("\n")]);
    const code = [];
    if (frame.kind === "inspection" && values.source) code.push(["Effective source", values.source]);
    if (frame.kind === "edit" || frame.kind === "verdict") {
      if (frame.source_before) code.push(["Effective source before repair", frame.source_before]);
      if (frame.source_after) code.push(["Submitted source", frame.source_after]);
    }
    return {title, rows, code};
  }
  if (typeof module !== "undefined" && module.exports) module.exports = {describeFrame};
  if (typeof document === "undefined") return;

  const id = (name) => document.getElementById(name);
  const make = (tag, value) => {
    const el = document.createElement(tag);
    if (value != null) el.textContent = String(value);
    return el;
  };
  const data = window.PATCHWORK_TRACE;
  const api = window.TraceStudy;
  const mode = new URLSearchParams(location.search).get("view");
  const compact = mode === "lab" || mode === "replay";
  if (compact) {
    document.documentElement.setAttribute("data-compact", "");
    if (window !== window.top) document.documentElement.setAttribute("data-embedded", "");
    const back = "./?view=" + mode;
    id("home").href = back;
    id("legacy").href = back;
    id("legacy").textContent = mode === "lab" ? "Return to the training lab" : "Return to the episode replay";
  }
  const names = {
    trained: "Your investigator", untrained: "Untrained", no_owner_evidence: "Owner evidence hidden",
    no_source_evidence: "Source evidence hidden", reference: "Scripted reference"
  };
  const memberLabel = (member) => {
    const [scope, edit] = member.split("-");
    return owners[scope] + " · " + (edit === "bound" ? "reversed bound" : "wrong threshold");
  };
  function download(filename, object) {
    const link = make("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(object, null, 2) + "\n"], {type: "application/json"}));
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  let model, score, recordings, episode, current = 0, ownReplay = false;
  const ready = api && data?.replays?.length === 4 && data.train?.length && data.test?.length;
  if (ready) {
    id("controls").hidden = false;
    id("reader").hidden = false;
    id("fallback").hidden = true;
    const metric = data.published.policies.trained;
    id("published-metric").textContent = metric.all_four + " / " + metric.layouts + " layouts";
    id("repro-seed").textContent = data.replays[0].seed;
    for (const entry of data.replays) id("case-picker").add(new Option(memberLabel(entry.member), entry.member));
  }
  function updateSession(message) {
    const frozen = !!score;
    id("batch").disabled = id("train").disabled = frozen || model.episodes >= data.train.length;
    id("freeze").disabled = frozen;
    id("reset").disabled = !frozen && model.episodes === 0;
    id("scorecard").hidden = !frozen;
    id("session").toggleAttribute("data-frozen", frozen);
    id("count").textContent = model.episodes + " of " + data.train.length + " training episodes";
    id("progress").max = data.train.length;
    id("progress").value = model.episodes;
    id("status").textContent = message;
  }
  function reset() {
    model = api.create();
    score = null;
    id("batch").value = "all";
    updateSession("The frozen test uses " + data.test.length / 4 + " held-out layouts with four cases each.");
  }
  function scoreRow(label, values) {
    const row = make("tr");
    const title = make("th", label);
    title.scope = "row";
    row.append(title, ...values.map((v) => make("td", v)));
    return row;
  }
  if (ready) {
    reset();
    id("train").addEventListener("click", () => {
      const count = id("batch").value === "all" ? data.train.length - model.episodes : Number(id("batch").value);
      const before = model.episodes;
      api.train(model, count);
      updateSession("Trained on " + (model.episodes - before) + " episodes. Freeze to test this policy.");
      if (id("train").disabled) id("freeze").focus({preventScroll: true});
    });
    id("freeze").addEventListener("click", () => {
      score = api.test(model);
      const result = score.policies.trained;
      id("result-note").textContent = "After " + model.episodes + " training episodes, your investigator repaired all four cases in " + result.all_four + " of " + result.layouts + " unseen layouts.";
      const matrix = id("case-scores").tBodies[0];
      matrix.replaceChildren();
      for (const [scope, label] of Object.entries(owners)) {
        const counts = ["threshold", "bound"].map((edit) => {
          const entry = result.per_case[scope + "-" + edit];
          return entry.verified + " / " + entry.episodes;
        });
        matrix.append(scoreRow(label, counts));
      }
      id("errors").textContent = "Across " + result.episodes + " cases, the policy chose the wrong owner " + result.wrong_owner + " times and the wrong edit " + result.wrong_edit + " times. It submitted incomplete evidence in " + result.unsupported_evidence + " cases. " + result.healthy_regressions + " of " + result.healthy_siblings + " previously healthy siblings regressed.";
      const comparisons = id("scores").tBodies[0];
      comparisons.replaceChildren();
      for (const [key, label] of Object.entries(names)) {
        const policy = score.policies[key];
        comparisons.append(scoreRow(label, [policy.all_four + " / " + policy.layouts]));
      }
      updateSession("Policy frozen. The test used the same four cases for each policy.");
      id("result-title").focus();
    });
    id("reset").addEventListener("click", () => { reset(); id("train").focus(); });
    id("save-policy").addEventListener("click", () => download("patchwork-trace-policy.json", api.checkpoint(model)));
    id("save-score").addEventListener("click", () => download("patchwork-trace-scorecard.json", score));
  }

  function fields(entries) {
    const list = make("dl");
    list.className = "trace-fields";
    for (const [key, value] of entries) {
      if (value != null && value !== "") list.append(make("dt", key), make("dd", value));
    }
    return list;
  }
  function showCode(entries) {
    const pair = make("div");
    pair.className = "code-pair trace-source";
    for (const [name, code] of entries) {
      if (!code) continue;
      const panel = make("div");
      panel.append(make("h4", name), make("pre", code));
      pair.append(panel);
    }
    return pair;
  }
  function present(frame) {
    const {title, rows, code} = describeFrame(frame);
    id("event-title").textContent = title;
    id("event-body").textContent = frame.body;
    const box = id("evidence");
    box.replaceChildren(fields(rows));
    if (code.length) box.append(showCode(code));
    id("record").textContent = JSON.stringify(frame.record, null, 2);
    id("raw").open = false;
  }
  function showFrame(index, syncUrl) {
    current = Math.min(episode.frames.length - 1, Math.max(0, index));
    const frame = episode.frames[current];
    id("event-picker").value = String(current);
    id("events").querySelectorAll("button").forEach((button, i) => {
      if (i === current) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    });
    present(frame);
    id("previous").disabled = current === 0;
    id("next").disabled = current === episode.frames.length - 1;
    id("position").textContent = (current + 1) + " of " + episode.frames.length + " · " + frame.title;
    id("event-pane").scrollTop = 0;
    if (syncUrl) {
      const path = ownReplay ? "my-replay" : "replay";
      history.replaceState(null, "", "#" + path + "/" + episode.member + "/" + (current + 1));
    }
  }
  function selectCase(member, step, syncUrl) {
    episode = recordings.find(entry => entry.member === member) ?? recordings[0];
    id("case-picker").value = episode.member;
    id("event-picker").replaceChildren();
    id("events").replaceChildren();
    episode.frames.forEach((frame, i) => {
      id("event-picker").add(new Option((i + 1) + ". " + frame.title, String(i)));
      const item = make("li");
      const button = make("button", frame.title);
      button.type = "button";
      button.addEventListener("click", () => showFrame(i, true));
      item.append(button);
      id("events").append(item);
    });
    showFrame(step, syncUrl);
  }
  function route(event) {
    const [view, member, step] = location.hash.slice(1).split("/");
    const replay = view === "replay" || view === "my-replay" || (mode === "replay" && !view);
    id("training").hidden = replay;
    id("replay").hidden = !replay;
    const currentView = replay ? "replay" : "training";
    id("jump").href = "#" + currentView;
    id("jump").textContent = "Skip to " + currentView;
    for (const name of ["train", "replay"]) {
      const tab = id("nav-" + name);
      if ((name === "replay") === replay) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    }
    document.title = (replay ? "Four-case episode replay" : "Train the end-to-end investigator") + " · EvalSim Patchwork Lab";
    if (replay && ready) {
      ownReplay = view === "my-replay" && !!score;
      recordings = ownReplay ? api.replay(model) : data.replays;
      const origin = ownReplay ? "Your frozen investigator after " + model.episodes + " training episodes" : "Published investigator";
      id("replay-note").textContent = origin + " · Held-out layout " + recordings[0].seed + ". Each case starts with the same export failure.";
      const alternate = id("alternate");
      alternate.hidden = !score;
      alternate.href = ownReplay ? "#replay" : "#my-replay";
      alternate.textContent = ownReplay ? "View published replay" : "View my investigator";
      const ordinal = Number(step);
      selectCase(member, Number.isSafeInteger(ordinal) && ordinal >= 1 ? ordinal - 1 : 0, false);
    }
    if (event) id(currentView).focus({preventScroll: true});
  }
  id("case-picker").addEventListener("change", (event) => selectCase(event.target.value, current, true));
  id("event-picker").addEventListener("change", (event) => showFrame(Number(event.target.value), true));
  id("previous").addEventListener("click", () => {
    showFrame(current - 1, true);
    if (id("previous").disabled) id("next").focus({preventScroll: true});
  });
  id("next").addEventListener("click", () => {
    showFrame(current + 1, true);
    if (id("next").disabled) id("previous").focus({preventScroll: true});
  });
  route();
  window.addEventListener("hashchange", route);
})();
