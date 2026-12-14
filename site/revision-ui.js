"use strict";

(() => {
  const owners = {shared: "Shared policy", local: "Local override"};
  const edits = {threshold: "Correct the threshold", bound: "Correct the bound"};
  const profileRule = typeof module !== "undefined" && module.exports ? require("./profile-lookup.js") : window.ProfileLookup;
  const consumerPolicy = typeof module !== "undefined" && module.exports ? require("./consumer-contract.js") : window.ConsumerContract;
  const human = (key) => key.replaceAll("_", " ").replace(/\bid\b/g, "ID").replace(/^./, (s) => s.toUpperCase());

  // Build the explanation from the records this investigator actually read.
  function resolveHandler(configuration, registry) {
    const schema = configuration.export_schema;
    const min = registry.preferred_min, max = registry.preferred_max;
    const range = min === max ? "v" + min + " only" : "v" + min + "–v" + max;
    const handler = schema >= min && schema <= max ? "preferred" : "fallback";
    let reason;
    if (schema < min) reason = "v" + schema + " is below the minimum v" + min;
    else if (schema > max) reason = "v" + schema + " exceeds the maximum v" + max;
    else reason = "v" + schema + " is in the inclusive range";
    return {configuration: configuration.component, schema, registry: registry.component, min, max, range, handler, reason};
  }

  // Each inspection is presented with the evidence visible before the action.
  // Its resulting record can supply the selector for the following inspection.
  function frames(member) {
    const initial = member.initial;
    const report = initial.data;
    const result = [{kind: "report", title: "Export failure", rows: [
      ["Export", report.component], ["Observed retention", report.actual + " days"],
      ["Expected cap", report.expected + " days"], ["Source snapshots", report.source_snapshots]
    ], text: report.summary, raw: initial}];
    let previous = report, binding, configuration, manifest, rule;
    for (const step of member.trace) {
      const observed = step.observation.data;
      if (step.action.type === "inspect") {
        const level = result.length;
        const choices = previous.links.map(link => ({...link, chosen: link.component === step.action.component}));
        const rows = [["From record", previous.component]];
        if (observed.selector_name) rows.push(["Read from " + human(observed.kind).toLowerCase(), human(observed.selector_name) + " · " + observed.selector]);
        if (observed.export_profile) {
          manifest = observed;
          rows.push(["Export profile", manifest.export_profile]);
        }
        if (observed.kind === "configuration" && Number.isInteger(observed.export_schema)) {
          configuration = observed;
          rows.push(["Export schema", "v" + configuration.export_schema]);
        }
        const registry = observed.kind === "registry" ? observed : previous.kind === "registry" ? previous : null;
        const resolution = registry && resolveHandler(configuration, registry);
        if (resolution) {
          rows.push(["Schema from configuration", resolution.configuration], ["Handler registry", registry.component]);
          // At the registry read, the handler action is still in the future.
          if (previous === registry) resolution.chosen = choices.find(link => link.chosen).key;
          else {
            for (const link of registry.links) rows.push([human(link.key) + (manifest ? " handler" : " source"), link.component]);
          }
        }
        let lookup = null;
        if (observed.kind === "handler") {
          lookup = profileRule.read(manifest, observed);
          rows.push(["Fields declared by this handler", observed.profile_fields.map(row => row.profile + "." + row.field).join("\n")]);
        } else if (previous.kind === "handler") {
          rule = observed;
          lookup = profileRule.read(manifest, previous, step.action.component);
          rows.push(["Handler record", previous.component], ["Profile from manifest", manifest.component]);
        }
        if (observed.kind === "source" && observed.links.length) {
          for (const link of observed.links) {
            rows.push([link.effective_rule === observed.component ? "Inherits this rule" : "Uses its own rule", link.component]);
          }
        }
        const contract = observed.kind === "consumer" ? consumerPolicy.read(report, rule, observed, binding) : null;
        if (contract) {
          rows.push(["Consumer", contract.consumer], ["Uses rule", observed.effective_rule],
            ["Relationship to inspected rule", contract.inherits ? "Inherits" : "Overrides"],
            ["Requested retention", contract.request + " days"], ["Required result", contract.expected + " days"]);
        }
        if (observed.candidates) {
          binding = observed;
          rows.push(["Shared policy", binding.candidates.shared], ["Local override", binding.candidates.local]);
        }
        const kind = previous.kind === "handler" ? "Retention rule" : resolution?.chosen && !manifest ? "Handler source" : human(observed.kind);
        result.push({kind: "inspect", level, title: "Level " + level + " · " + kind, rows,
          selectorLabel: previous.selector_name && human(previous.selector_name), selector: previous.selector, selected: step.action.component,
          resolution, lookup, contract,
          text: observed.summary, choices, code: observed.source ? [[manifest ? "Source inspected" : "Effective source", observed.source]] : [], raw: {evidence: previous, transition: step}});
        previous = observed;
      } else {
        const choice = step.decision;
        const contract = previous.kind === "consumer" ? consumerPolicy.read(report, rule, previous, binding, step.action) : null;
        const source = contract ? rule : previous;
        const scope = contract ? contract.scope : choice.scope;
        const code = [
          ["Source the investigator read", source.source],
          ["Active source before edit", observed.source_before],
          ["Source after applying edit", observed.source_after],
        ];
        result.push({kind: "patch", title: contract ? "Patch decision" : "Repair decisions", contract, rows: [
          ["Repair owner", owners[scope]], ["Source edit", edits[step.action.edit]], ["Destination", step.action.component],
          ["Target contract", report.expected + " days"], contract ? ["Opened consumer contract", contract.expected + " days"] : ["Sibling contract", binding.sibling_expected + " days"],
          ["Cited evidence", step.action.evidence.join("\n")]
        ], code, raw: {binding, source, ...(contract && {consumer: previous}), action: step.action, decision: choice}});
        result.push({kind: "verdict", title: "Grader verdict", text: observed.passed ? "Repair verified" : "Repair rejected", rows: [
          ["First choices correct", observed.first_choice_correct.filter(Boolean).length + " / " + observed.first_choice_correct.length], ["First wrong level", observed.first_wrong_level ?? "None"],
          ["Evidence chain", observed.evidence_complete ? "Complete" : "Incomplete"], ["Owner", observed.scope_correct ? "Correct" : "Incorrect"],
          ["Source edit", observed.edit_correct ? "Correct" : "Incorrect"], ["Target checks", observed.target_passed ? "Passed" : "Failed"],
          [contract ? "Healthy consumer regressions" : "Sibling regressions", observed.sibling_regressions + " / " + observed.healthy_siblings],
          ...(contract ? [["Consumer contracts passed", observed.siblings_passed + " / " + observed.siblings],
            ...observed.outcomes.map(check => [check.component,
              check.before + " → " + check.after + " days · needs " + check.expected + " · " + (check.passed ? "Passed" : "Failed")])] : []),
          ["Active record chain", observed.active_route.join("\n")]
        ], raw: step.observation});
      }
    }
    return result;
  }
  function compare(pair) {
    const paths = pair.members.map(frames);
    const first = paths[0].findIndex((left, index) => {
      const right = paths[1][index];
      if (left.kind === "inspect") return left.selected !== right.selected;
      return left.kind === "patch" && left.contract && (
        left.raw.action.component !== right.raw.action.component || left.raw.action.edit !== right.raw.action.edit
      );
    });
    const evidence = paths[0].findIndex((left, index) => {
      if (left.kind !== "inspect") return false;
      const a = left.raw.transition.observation.data, b = paths[1][index].raw.transition.observation.data;
      if (a.kind === "consumer" && b.kind === "consumer") return a.expected !== b.expected;
      if (a.kind === "registry" && b.kind === "registry") {
        return a.preferred_min !== b.preferred_min || a.preferred_max !== b.preferred_max;
      }
      if (a.kind === "handler" && b.kind === "handler") {
        const keys = record => record.profile_fields.map(row => row.profile + "." + row.field).sort().join("\n");
        return keys(a) !== keys(b);
      }
      return a.selector_name === "active_revision" && a.selector !== b.selector;
    });
    return {paths, first, evidence};
  }
  function contractNote(frames, evidence) {
    const [a, b] = frames.map(frame => frame.contract);
    const patch = a.scope !== null;
    const sharedRead = a.record === b.record ? "Both runs opened the same consumer. " : "";
    let note = (evidence ? "First different evidence. " : "") + sharedRead;
    if (a.expected === b.expected && a.inherits === b.inherits && a.request === b.request) {
      note += consumerPolicy.explain(a, "Each run");
    } else {
      note += consumerPolicy.explain(a, "A") + " " + consumerPolicy.explain(b, "B");
    }
    if (patch) {
      const fix = scope => scope === "shared" ? "a shared fix" : "a local override";
      note += a.scope === b.scope ? " The agent submitted " + fix(a.scope) + " in both systems." :
        " The agent submitted " + fix(a.scope) + " in A and " + fix(b.scope) + " in B.";
    }
    return note;
  }
  function lookupNote(frames, evidence, first) {
    const [a, b] = frames.map(frame => frame.lookup);
    function declaration(item, system) {
      if (item.fields.includes("retention")) return system + " declares " + item.profile + ".retention.";
      const keys = item.fields.map(field => item.profile + "." + field).join(", ");
      return (keys ? system + " lists " + keys : system + " has no fields for " + item.profile) +
        ", so its handler default supplies retention.";
    }
    let note = (first ? "First different choice. " : evidence ? "First different evidence. " : "") +
      declaration(a, "A") + " " + declaration(b, "B");
    if (a.chosen !== null && b.chosen !== null) {
      const choice = item => profileRule.describe(item.chosen, item.profile).toLowerCase();
      note += a.chosen === b.chosen ? " The agent opened the same " + choice(a) + " in both runs." :
        " The agent opened the " + choice(a) + " in A and the " + choice(b) + " in B.";
    }
    return note;
  }
  const presentation = {frames, compare, lookupNote, contractNote};
  if (typeof module !== "undefined" && module.exports) module.exports = presentation;
  if (typeof window !== "undefined") window.PairedReplay = presentation;
  if (typeof document === "undefined" || ["scale", "localization", "group-choice"].includes(document.documentElement.dataset.study)) return;

  const id = (key) => document.getElementById(key);
  const make = (name, text) => {
    const el = document.createElement(name);
    if (text != null) el.textContent = text;
    return el;
  };
  const study = document.documentElement.dataset.study || "revision";
  const registryStudy = study === "registry", consumerStudy = study === "consumer";
  const profileStudy = study === "profile" || consumerStudy;
  const visualStudy = registryStudy || profileStudy;
  const api = {consumer: window.ConsumerStudy, registry: window.RegistryStudy, profile: window.ProfileStudy, revision: window.RevisionStudy}[study];
  const data = {consumer: window.PATCHWORK_CONSUMER, registry: window.PATCHWORK_REGISTRY, profile: window.PATCHWORK_PROFILE, revision: window.PATCHWORK_REVISION}[study];
  const mode = new URLSearchParams(location.search).get("view");
  if (mode === "lab" || mode === "replay") {
    document.documentElement.setAttribute("data-compact", "");
    if (window !== window.top) document.documentElement.setAttribute("data-embedded", "");
    id("home").href = id("legacy").href = "./?view=" + mode;
    id("legacy").textContent = mode === "lab" ? "Return to the training lab" : "Return to the episode replay";
  }
  const ready = api && data?.replay?.members?.length === 2;
  let model, score, ownPair, pair, comparison, own = false, current = 0;
  let playbackTimer = null, previewTarget = null;
  const hasMap = visualStudy && ready && window.RegistryMap;
  const replayMap = hasMap && window.RegistryMap.mount(id("registry-map"), seek);
  const previewMap = hasMap && window.RegistryMap.mount(id("registry-preview"), (index, members) => {
    previewTarget = {index, members};
    location.hash = (score ? "my-replay/" : "replay/") + (index + 1);
  });

  function updatePreview() {
    if (!visualStudy) return;
    const previewPair = score ? ownPair : data.replay;
    const sourceFrame = previewPair.members[0].route.length + Number(consumerStudy);
    const metric = score ? score.summary : data.trained.summary;
    id("published-title").textContent = score ? "Your frozen replay" : "Published replay";
    id("published-metric").textContent = metric.both_repaired + " / " + metric.layouts + " held-out pairs repaired";
    id("preview-link").href = score ? "#my-replay/" + (sourceFrame + 1) : "#divergence";
    if (previewMap) previewMap.update(previewPair, sourceFrame);
  }

  function stopPlayback() {
    if (playbackTimer === null) return;
    clearInterval(playbackTimer);
    playbackTimer = null;
    updatePlayButton();
  }
  function updatePlayButton() {
    if (!replayMap || !comparison) return;
    const ended = current === comparison.paths[0].length - 1;
    id("map-play").textContent = playbackTimer !== null ? "Pause" : ended ? "Replay" : "Play";
  }
  function play() {
    if (current === comparison.paths[0].length - 1) show(0, true);
    playbackTimer = setInterval(() => {
      show(current + 1, true);
      if (current === comparison.paths[0].length - 1) stopPlayback();
    }, 1800 / Number(id("map-speed").value));
    updatePlayButton();
  }
  function seek(index) {
    stopPlayback();
    show(index, true);
  }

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
    updatePreview();
  }
  function freeze() {
    score = api.test(model);
    if (visualStudy) {
      ownPair = api.replay(model);
      updatePreview();
    }
    const grade = score.summary;
    id("result-note").textContent = "After " + model.episodes + " training episodes, your investigator repaired both members in " + grade.both_repaired + " of " + grade.layouts + " held-out pairs.";
    const routeNames = {consumer: "Eight-record route", profile: "Seven-record route", registry: "Six-record route", revision: "Five-record route"};
    const metrics = [[routeNames[study], grade.route_correct]];
    if (visualStudy) metrics.push([profileStudy ? "Handler choice" : "Handler source", grade.handler_correct]);
    if (profileStudy) metrics.push(["Retention rule choice", grade.rule_correct]);
    if (consumerStudy) metrics.push(["Inheriting consumer", grade.consumer_correct]);
    metrics.push([consumerStudy ? "Patch scope" : "Repair owner", grade.owner_correct], ["Source edit", grade.edit_correct], ["Verified repair", grade.full_repairs]);
    drawTable("stages", metrics.map(([key, n]) => [key, n + " / " + grade.episodes]));
    if (consumerStudy) id("consumer-results").textContent = grade.consumers_passed + " of " +
      grade.consumers_checked + " consumer contracts passed. " + grade.sibling_regressions + " healthy consumer regressions.";
    const names = {trained:"Your investigator", untrained:"Untrained", masked_manifest:"Active revision hidden", masked_schema:"Export schema hidden", masked_range:"Registry range hidden", always_preferred:"Always preferred", masked_profile:"Export profile hidden", masked_fields:"Handler fields hidden", always_default:"Always handler default", masked_contract:"Consumer contract hidden", masked_relationship:"Dependency relationship hidden", always_shared:"Always shared", always_local:"Always local", wrong_route:"Wrong route", reference:"Scripted reference"};
    drawTable("scores", Object.entries(score.policies).map(([key, s]) => [names[key] ?? human(key), s.both_repaired + " / " + s.layouts]));
    update("Policy frozen. Replay both episodes to inspect its choices.");
    id("result-title").focus();
  }
  function download(name, object) {
    const link = make("a");
    const url = URL.createObjectURL(new Blob([JSON.stringify(object, null, 2) + "\n"], {type:"application/json"}));
    link.href = url;
    link.download = "patchwork-" + study + "-" + name + ".json";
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
  if (replayMap) {
    id("visual-replay").hidden = id("map-play").hidden = id("speed-control").hidden = false;
    id("map-play").addEventListener("click", () => playbackTimer === null ? play() : stopPlayback());
    id("map-speed").addEventListener("change", () => {
      if (playbackTimer === null) return;
      stopPlayback();
      play();
    });
    window.addEventListener("pagehide", stopPlayback);
    document.addEventListener("visibilitychange", () => { if (document.hidden) stopPlayback(); });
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
    if (replayMap) {
      replayMap.update(pair, current);
      updatePlayButton();
    }
    const title = frames[0].title === frames[1].title ? frames[0].title : "Level " + current + " · Inspect records";
    id("event-title").textContent = title;
    let note = "";
    if (frames[0].contract) {
      note = contractNote(frames, current === evidence);
    } else if (frames[0].lookup) {
      note = lookupNote(frames, current === evidence, current === first);
    } else if (current === first && registryStudy) {
      const [a, b] = frames.map(f => f.resolution);
      const condition = (item, label) => (item.handler === "preferred" ? "fits " : "falls outside ") +
        label + "’s " + item.range + " range";
      note = "First different choice. Schema v" + a.schema + " " + condition(a, "A") + " and " +
        condition(b, "B") + ". The agent opened the " + a.chosen + " handler in A and the " + b.chosen + " in B.";
    } else if (current === evidence && registryStudy) {
      const [a, b] = frames.map(f => f.resolution);
      const lower = a.min !== b.min;
      note = "First different evidence. Both exports use schema v" + a.schema +
        ". The registry’s " + (lower ? "minimum" : "maximum") + " is v" +
        (lower ? a.min : a.max) + " in A and v" + (lower ? b.min : b.max) + " in B.";
    } else if (current === first) note = "First different choice. Each manifest names a different active revision. The investigator now opens a different record in each system.";
    else if (current === evidence) note = "First different evidence. The investigator opened the same manifest in both systems. Its active revision differs.";
    else if (frames[0].kind === "report") note = "Both episodes begin with this report. Step forward to see which record the investigator opens.";
    else if (frames[0].kind === "patch") note = "The investigator selects a destination and an edit. The grader applies that operation to the active source in each system.";
    else if (frames[0].kind === "verdict") note = "The grader checks the submitted evidence, target behavior and siblings in each system.";
    else if (frames[0].resolution) note = "The preferred handler serves schemas within its inclusive range. Other schemas use the fallback.";
    else note = "Compare the selector on the previous record with the choices available to the investigator.";
    if (!frames[0].contract && first < 0 && (!profileStudy || current > pair.members[0].route.length)) note += " This investigator followed the same records in both episodes.";
    id("event-note").textContent = note;
    id("choice").hidden = frames[0].kind !== "inspect" && !frames[0].contract;
    if (!id("choice").hidden) {
      const rows = [];
      if (frames[0].selectorLabel) rows.push([frames[0].selectorLabel, frames.map(f => f.selector)]);
      if (frames[0].resolution) {
        rows.push(
          ["Export schema", frames.map(f => "v" + f.resolution.schema)],
          ["Preferred range", frames.map(f => f.resolution.range)],
          ["Eligibility", frames.map(f => f.resolution.reason)],
          ["Registry resolves to", frames.map(f => human(f.resolution.handler))],
        );
        if (frames[0].resolution.chosen) rows.push([profileStudy ? "Handler opened" : "Agent chose", frames.map(f => human(f.resolution.chosen))]);
      }
      if (frames[0].lookup) {
        rows.push(["Profile from manifest", frames.map(f => f.lookup.profile)],
          ["Rule supplied by", frames.map(f => profileRule.describe(f.lookup.expected, f.lookup.profile))]);
        if (frames[0].lookup.chosen !== null) {
          rows.push(["Rule opened", frames.map(f => profileRule.describe(f.lookup.chosen, f.lookup.profile))]);
        }
      }
      if (frames[0].contract) {
        rows.push(["Target needs", frames.map(f => f.contract.target + " days")],
          ["Consumer needs", frames.map(f => f.contract.expected + " days for " + f.contract.request + " requested")],
          ["Relationship", frames.map(f => f.contract.inherits ? "Inherits this rule" : "Uses its own override")]);
        if (frames[0].kind === "patch") rows.push(["Patch submitted", frames.map(f => owners[f.contract.scope])]);
      }
      if (frames[0].kind === "inspect") rows.push(["Opened record", frames.map(f => f.selected)]);
      if (!visualStudy && current === evidence) rows.push(["Active revision read", frames.map(f => f.raw.transition.observation.data.selector)]);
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
    if (visualStudy) {
      const schemaLink = id("schema-link");
      const lookup = frames[0].lookup;
      const contract = frames[0].contract;
      schemaLink.hidden = !frames[0].resolution && !lookup && !contract;
      if (!schemaLink.hidden) {
        schemaLink.textContent = contract ? "Rule dependencies" : lookup ? "Export profile" : "Export schema";
        const record = contract ? contract.rule : lookup ? lookup.manifest : frames[0].resolution.configuration;
        const index = paths[0].findIndex(f => f.selected === record);
        schemaLink.href = "#" + origin + "replay/" + (index + 1);
      }
    }
    if (current === first && evidence >= 0) {
      jump.href = "#" + origin + "replay/" + (evidence + 1);
      jump.textContent = consumerStudy ? "Compare consumer contracts" : profileStudy ? "Handler fields" : registryStudy ? "Registry limits" : "Read the manifest evidence";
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
    stopPlayback();
    const [view, ordinal] = location.hash.slice(1).split("/");
    const wantsOwn = view === "my-replay" || view === "my-divergence";
    const replay = wantsOwn || view === "replay" || view === "divergence" || (!view && mode === "replay");
    const enteringReplay = replay && id("replay").hidden;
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
    const titles = {consumer:["The consumer contract", "Consumer contract replay"], profile:["The export profile", "Export profile replay"], registry:["The handler registry", "Handler registry replay"], revision:["The active-revision pair", "Active-revision replay"]};
    const title = titles[study][replay ? 1 : 0];
    document.title = title + " · EvalSim Patchwork Lab";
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
      const fork = consumerStudy && comparison.first < 0 ? pair.members[0].route.length + 1 : comparison.first;
      show(marked ? fork : Number.isSafeInteger(step) && step > 0 ? step - 1 : 0, false);
    }
    const target = enteringReplay && previewTarget && id("registry-map").querySelector(
      '[data-map-frame="' + previewTarget.index + '"][data-map-members="' + previewTarget.members + '"]'
    );
    previewTarget = null;
    if (target) {
      target.focus({preventScroll: true});
      target.scrollIntoView({block: "center", inline: "nearest", behavior: "instant"});
    } else if (event) id(active).focus({preventScroll: true});
    if (!target && event && visualStudy && enteringReplay) {
      const top = id("replay").getBoundingClientRect().top + window.scrollY;
      window.scrollTo({top: Math.max(0, top - 8), behavior: "instant"});
    }
  }
  id("event-picker").addEventListener("change", () => seek(Number(id("event-picker").value)));
  for (const [key, offset, other] of [["previous", -1, "next"], ["next", 1, "previous"]]) {
    id(key).addEventListener("click", () => {
      seek(current + offset);
      if (id(key).disabled) id(other).focus({preventScroll: true});
    });
  }
  route();
  window.addEventListener("hashchange", route);
})();
