"use strict";

(() => {
  const owners = {shared: "Shared policy", local: "Local override"};
  const edits = {threshold: "Correct the threshold", bound: "Correct the bound"};
  const human = (key) => key.replaceAll("_", " ").replace(/\bid\b/g, "ID").replace(/^./, (s) => s.toUpperCase());

  // Each inspection is presented with the evidence visible before the action.
  // Its resulting record can supply the selector for the following inspection.
  function frames(member) {
    const initial = member.initial;
    const report = initial.data;
    const result = [{kind: "report", title: "Export failure", rows: [
      ["Export", report.component], ["Observed retention", report.actual + " days"],
      ["Expected cap", report.expected + " days"], ["Source snapshots", report.source_snapshots]
    ], text: report.summary, raw: initial}];
    let previous = report, binding;
    for (const step of member.trace) {
      const observed = step.observation.data;
      if (step.action.type === "inspect") {
        const level = result.length;
        const choices = previous.links.map(link => ({...link, chosen: link.component === step.action.component}));
        const rows = [["From record", previous.component]];
        if (observed.selector_name) rows.push(["Read from " + human(observed.kind).toLowerCase(), human(observed.selector_name) + " · " + observed.selector]);
        if (observed.candidates) {
          binding = observed;
          rows.push(["Shared policy", binding.candidates.shared], ["Local override", binding.candidates.local]);
        }
        result.push({kind: "inspect", level, title: "Level " + level + " · " + human(observed.kind), rows,
          selectorLabel: human(previous.selector_name), selector: previous.selector, selected: step.action.component,
          text: observed.summary, choices, code: observed.source ? [["Effective source", observed.source]] : [], raw: {evidence: previous, transition: step}});
        previous = observed;
      } else {
        const choice = step.decision;
        const code = [
          ["Source the investigator read", previous.source],
          ["Active source before edit", observed.source_before],
          ["Source after applying edit", observed.source_after],
        ];
        result.push({kind: "patch", title: "Repair decisions", rows: [
          ["Repair owner", owners[choice.scope]], ["Source edit", edits[choice.edit]], ["Destination", step.action.component],
          ["Target contract", report.expected + " days"], ["Sibling contract", binding.sibling_expected + " days"],
          ["Cited evidence", step.action.evidence.join("\n")]
        ], code, raw: {binding, source: previous, action: step.action, decision: choice}});
        result.push({kind: "verdict", title: "Grader verdict", text: observed.passed ? "Repair verified" : "Repair rejected", rows: [
          ["First choices correct", observed.first_choice_correct.filter(Boolean).length + " / 5"], ["First wrong level", observed.first_wrong_level ?? "None"],
          ["Evidence chain", observed.evidence_complete ? "Complete" : "Incomplete"], ["Owner", observed.scope_correct ? "Correct" : "Incorrect"],
          ["Source edit", observed.edit_correct ? "Correct" : "Incorrect"], ["Target checks", observed.target_passed ? "Passed" : "Failed"],
          ["Sibling regressions", observed.sibling_regressions + " / " + observed.healthy_siblings], ["Active record chain", observed.active_route.join("\n")]
        ], raw: step.observation});
      }
    }
    return result;
  }
  function compare(pair) {
    const paths = pair.members.map(frames);
    const first = paths[0].findIndex((left, index) => left.kind === "inspect" &&
      left.raw.transition.action.component !== paths[1][index].raw.transition.action.component);
    const evidence = paths[0].findIndex((left, index) => {
      if (left.kind !== "inspect") return false;
      const a = left.raw.transition.observation.data, b = paths[1][index].raw.transition.observation.data;
      return a.selector_name === "active_revision" && a.selector !== b.selector;
    });
    return {paths, first, evidence};
  }
  if (typeof module !== "undefined" && module.exports) module.exports = {frames, compare};
  if (typeof document === "undefined") return;

  const id = (key) => document.getElementById(key);
  const make = (name, text) => {
    const el = document.createElement(name);
    if (text != null) el.textContent = text;
    return el;
  };
  const api = window.RevisionStudy, data = window.PATCHWORK_REVISION;
  const mode = new URLSearchParams(location.search).get("view");
  if (mode === "lab" || mode === "replay") {
    document.documentElement.setAttribute("data-compact", "");
    id("home").href = id("legacy").href = "./?view=" + mode;
    id("legacy").textContent = mode === "lab" ? "Return to the training lab" : "Return to the episode replay";
  }
  const ready = api && data?.replay?.members?.length === 2;
  let model, score, ownPair, pair, comparison, own = false, current = 0;

  function drawTable(key, entries) {
    const body = id(key).tBodies[0];
    body.replaceChildren();
    for (const [label, value] of entries) {
      const row = make("tr"), name = make("th", label);
      name.scope = "row";
      row.append(name, make("td", value));
      body.append(row);
    }
  }
  function update(message) {
    const limit = data.config.train_episodes;
    id("count").textContent = model.episodes + " of " + limit + " training episodes";
    id("progress").max = limit;
    id("progress").value = model.episodes;
    id("batch").disabled = id("train").disabled = !!score || model.episodes >= limit;
    id("freeze").disabled = !!score;
    id("reset").disabled = !score && !model.episodes;
    id("scorecard").hidden = !score;
    id("session").toggleAttribute("data-frozen", !!score);
    id("status").textContent = message;
  }
  function reset() {
    model = api.create();
    score = ownPair = null;
    id("batch").value = "all";
    update("Test on " + data.config.held_out_layouts + " held-out layouts with two members each.");
  }
  function freeze() {
    score = api.test(model);
    const grade = score.summary;
    id("result-note").textContent = "After " + model.episodes + " training episodes, your investigator repaired both members in " + grade.both_repaired + " of " + grade.layouts + " held-out pairs.";
    const metrics = [["Five-record route", grade.route_correct], ["Repair owner", grade.owner_correct], ["Source edit", grade.edit_correct], ["Verified repair", grade.full_repairs]];
    drawTable("stages", metrics.map(([key, n]) => [key, n + " / " + grade.episodes]));
    const names = {trained:"Your investigator", untrained:"Untrained", masked_manifest:"Active revision hidden", wrong_route:"Wrong route", reference:"Scripted reference"};
    drawTable("scores", Object.entries(score.policies).map(([key, s]) => [names[key] ?? human(key), s.both_repaired + " / " + s.layouts]));
    update("Policy frozen. Replay both episodes to inspect its choices.");
    id("result-title").focus();
  }
  function download(name, object) {
    const link = make("a");
    const url = URL.createObjectURL(new Blob([JSON.stringify(object, null, 2) + "\n"], {type:"application/json"}));
    link.href = url;
    link.download = "patchwork-revision-" + name + ".json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  if (ready) {
    id("controls").hidden = id("reader").hidden = false;
    id("fallback").hidden = true;
    const s = data.trained.summary;
    id("published-metric").textContent = s.both_repaired + " / " + s.layouts + " pairs repaired";
    id("repro-seed").textContent = data.replay.seed;
    reset();
    id("train").addEventListener("click", () => {
      const before = model.episodes;
      const count = id("batch").value === "all" ? data.config.train_episodes - before : Number(id("batch").value);
      api.train(model, count);
      update("Trained on " + (model.episodes - before) + " episodes. Freeze to test this policy.");
      if (id("train").disabled) id("freeze").focus({preventScroll: true});
    });
    id("freeze").addEventListener("click", freeze);
    id("reset").addEventListener("click", () => { reset(); id("train").focus(); });
    id("save-policy").addEventListener("click", () => download("policy", api.checkpoint(model)));
    id("save-score").addEventListener("click", () => download("scorecard", score));
  }

  function panel(frame, label) {
    const box = make("article");
    box.className = "pair-member";
    box.append(make("h4", label));
    if (frame.text) box.append(make("p", frame.text));
    const list = make("dl");
    list.className = "trace-fields";
    for (const [key, value] of frame.rows) {
      if (value != null) list.append(make("dt", key), make("dd", value));
    }
    box.append(list);
    if (frame.choices?.length) {
      box.append(make("h5", "Available records"));
      const choices = make("ul");
      for (const c of frame.choices) {
        const li = make("li");
        li.append(make("code", c.key + " → " + c.component));
        if (c.chosen) {
          li.className = "chosen";
          li.append(make("small", "Chosen"));
        }
        choices.append(li);
      }
      box.append(choices);
    }
    for (const [key, source] of frame.code ?? []) {
      if (source) box.append(make("h5", key), make("pre", source));
    }
    return box;
  }
  function show(index, syncUrl) {
    const {paths, first, evidence} = comparison;
    current = Math.max(0, Math.min(paths[0].length - 1, index));
    const frames = paths.map(path => path[current]);
    const title = frames[0].title === frames[1].title ? frames[0].title : "Level " + current + " · Inspect records";
    id("event-title").textContent = title;
    let note = "";
    if (current === first) note = "First different choice. Each manifest names a different active revision. The investigator now opens a different record in each system.";
    else if (current === evidence) note = "First different evidence. The investigator opened the same manifest in both systems. Its active revision differs.";
    else if (frames[0].kind === "report") note = "Both episodes begin with this report. Step forward to see which record the investigator opens.";
    else if (frames[0].kind === "patch") note = "The investigator selects a destination and an edit. The grader applies that operation to the active source in each system.";
    else if (frames[0].kind === "verdict") note = "The grader checks the submitted evidence, target behavior and siblings in each system.";
    else note = "Compare the selector on the previous record with the choices available to the investigator.";
    if (first < 0) note += " This investigator followed the same records in both episodes.";
    id("event-note").textContent = note;
    id("choice").hidden = frames[0].kind !== "inspect";
    if (!id("choice").hidden) {
      const rows = [
        [frames[0].selectorLabel, frames.map(f => f.selector)],
        ["Opened record", frames.map(f => f.selected)],
      ];
      if (current === evidence) rows.push(["Active revision read", frames.map(f => f.raw.transition.observation.data.selector)]);
      const body = id("choice").tBodies[0];
      body.replaceChildren();
      for (const [name, values] of rows) {
        const tr = make("tr"), th = make("th", name);
        th.scope = "row";
        tr.append(th, ...values.map(value => make("td", value)));
        body.append(tr);
      }
    }
    id("members").replaceChildren(...frames.map((f,i) => panel(f, i ? "System B" : "System A")));
    id("event-picker").value = String(current);
    const jump = id("jump-difference");
    jump.hidden = first < 0;
    const origin = own ? "my-" : "";
    if (current === first && evidence >= 0) {
      jump.href = "#" + origin + "replay/" + (evidence + 1);
      jump.textContent = "Read the manifest evidence";
    } else {
      jump.href = "#" + origin + "divergence";
      jump.textContent = "First different choice";
    }
    id("raw").open = false;
    id("record").textContent = JSON.stringify(Object.fromEntries(frames.map((f,i) => [pair.members[i].member, f.raw])), null, 2);
    id("previous").disabled = current === 0;
    id("next").disabled = current === paths[0].length - 1;
    id("position").textContent = (current + 1) + " of " + paths[0].length;
    if (syncUrl) history.replaceState(null, "", "#" + (own ? "my-replay" : "replay") + "/" + (current + 1));
  }
  function route(event) {
    const [view, ordinal] = location.hash.slice(1).split("/");
    const wantsOwn = view === "my-replay" || view === "my-divergence";
    const replay = wantsOwn || view === "replay" || view === "divergence" || (!view && mode === "replay");
    document.documentElement.toggleAttribute("data-replaying", replay);
    id("training").hidden = replay;
    id("replay").hidden = !replay;
    const active = replay ? "replay" : "training";
    id("jump").href = "#" + active;
    id("jump").textContent = "Skip to " + active;
    for (const name of ["training", "replay"]) {
      if (active === name) id("nav-" + name).setAttribute("aria-current", "page");
      else id("nav-" + name).removeAttribute("aria-current");
    }
    document.title = (replay ? "Active-revision replay" : "The active-revision pair") + " · Patchwork Lab";
    if (replay && ready) {
      own = wantsOwn && !!score;
      if (own && !ownPair) ownPair = api.replay(model);
      pair = own ? ownPair : data.replay;
      comparison = compare(pair);
      id("replay-note").textContent = (own ? "Your frozen investigator after " + model.episodes + " training episodes" : "Published investigator") + " · Held-out layout " + pair.seed + "." + (wantsOwn && !own ? " Freeze a policy in this session to view your own replay." : "");
      id("alternate").hidden = !score;
      id("alternate").href = own ? "#replay" : "#my-replay";
      id("alternate").textContent = own ? "View published replay" : "View my investigator";
      const picker = id("event-picker");
      picker.replaceChildren();
      comparison.paths[0].forEach((frame, i) => {
        const title = frame.title === comparison.paths[1][i].title ? frame.title : "Level " + i + " · Inspect records";
        const marker = i === comparison.first ? " · First different choice" : i === comparison.evidence ? " · First different evidence" : "";
        picker.add(new Option(title + marker, String(i)));
      });
      const step = Number(ordinal);
      const marked = view === "divergence" || view === "my-divergence";
      show(marked ? comparison.first : Number.isSafeInteger(step) && step > 0 ? step - 1 : 0, false);
    }
    if (event) id(active).focus({preventScroll: true});
  }
  id("event-picker").addEventListener("change", () => show(Number(id("event-picker").value), true));
  for (const [key, offset, other] of [["previous", -1, "next"], ["next", 1, "previous"]]) {
    id(key).addEventListener("click", () => {
      show(current + offset, true);
      if (id(key).disabled) id(other).focus({preventScroll: true});
    });
  }
  route();
  window.addEventListener("hashchange", route);
})();
