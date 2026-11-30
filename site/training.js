"use strict";

(() => {
  const actionCount = 3;

  function createSession(data) {
    return {
      contexts: Object.create(null),
      randomState: data.policy_seed >>> 0,
      trainActions: [],
      verified: 0,
      test: null,
    };
  }

  function greedy(contexts, key) {
    const row = contexts[key];
    if (!row) return 0;
    let best = 0;
    let bestMean = -Infinity;
    for (let action = 0; action < actionCount; action++) {
      const mean = row.counts[action] ? row.reward_sums[action] / row.counts[action] : 0;
      if (mean > bestMean) {
        best = action;
        bestMean = mean;
      }
    }
    return best;
  }

  function draw(session) {
    session.randomState = (Math.imul(1664525, session.randomState) + 1013904223) >>> 0;
    return session.randomState / 4294967296;
  }

  function trainBatch(session, data, size) {
    if (session.test) throw new Error("The policy is frozen.");
    const end = Math.min(session.trainActions.length + size, data.train.length);
    for (let i = session.trainActions.length; i < end; i++) {
      const trial = data.train[i];
      const explore = data.epsilon > 0 && draw(session) < data.epsilon;
      const action = explore ? Math.floor(draw(session) * actionCount) : greedy(session.contexts, trial.context);
      const outcome = trial.outcomes[action];
      const row = session.contexts[trial.context] ??= {counts: [0, 0, 0], reward_sums: [0, 0, 0]};
      row.counts[action] += 1;
      row.reward_sums[action] += Math.round(100 * outcome.reward);
      session.trainActions.push(action);
      if (outcome.success) session.verified += 1;
    }
  }

  function freezeAndTest(session, data) {
    if (session.test) return session.test;
    const test = {trained: 0, untrained: 0, reference: 0, actions: []};
    for (const trial of data.test) {
      const action = greedy(session.contexts, trial.context);
      test.actions.push(action);
      if (trial.outcomes[action].success) test.trained += 1;
      if (trial.outcomes[0].success) test.untrained += 1;
      if (trial.reference.success) test.reference += 1;
    }
    session.test = test;
    return test;
  }

  function checkpoint(session, data) {
    return {
      format: "patchwork-bandit-v1",
      generator_version: "patchwork-1",
      corpus_version: 1,
      config: {
        start: 0, count: 3000, depth: "mixed", leaves: 1000, budget: 24,
        policy_seed: data.policy_seed, epsilon: data.epsilon,
      },
      training: {episodes: session.trainActions.length, source: "browser training prefix"},
      validation_curve: [],
      policy: {version: 1, contexts: JSON.parse(JSON.stringify(session.contexts))},
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {createSession, greedy, trainBatch, freezeAndTest, checkpoint};
  }
  if (typeof document === "undefined") return;

  const byId = (id) => document.getElementById(id);
  const mode = new URLSearchParams(location.search).get("view");
  if (mode === "replay") {
    byId("skip-lab").href = "#episode";
    byId("skip-lab").textContent = "Skip to episode replay";
    return;
  }
  if (mode === "lab") {
    document.documentElement.dataset.view = "lab";
    if (window.self !== window.top) document.querySelector(".training-heading").classList.add("sr-only");
    document.title = "EvalSim Patchwork Lab · Training lab";
    byId("training-title").setAttribute("aria-level", "1");
  }

  function downloadJson(file, data) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = file;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function start(data) {
    if (data?.version !== 1 || !data.train?.length || !data.test?.length || !data.published) {
      byId("lab-error").hidden = false;
      return;
    }
    const families = {
      retention: "Retention", review: "Review age", quorum: "Evidence quorum", redaction: "Label redaction",
      "review-age": "Review age", "evidence-quorum": "Evidence quorum", "label-redaction": "Label redaction",
    };
    const edits = data.action_labels;
    let session = createSession(data);
    const batch = byId("train-batch");
    const train = byId("train-run");
    const test = byId("test-run");
    const reset = byId("session-reset");
    const picker = byId("trial-picker");
    const published = data.published;
    const localNumber = (value) => value.toLocaleString("en-US");
    byId("published-note").textContent = "Published experiment · " + localNumber(published.trained.episodes) + " unseen systems";
    const publishedTable = byId("published-scores");
    publishedTable.replaceChildren();
    for (const [key, name] of [["untrained", "Untrained"], ["trained", "Trained"], ["reference", "Scripted reference"]]) {
      const score = published[key];
      const row = document.createElement("div");
      const title = document.createElement("span");
      title.textContent = name;
      const figure = document.createElement("strong");
      figure.textContent = localNumber(score.verified) + " / " + localNumber(score.episodes);
      const track = document.createElement("div");
      track.className = "score-track";
      track.setAttribute("aria-hidden", "true");
      const bar = document.createElement("i");
      bar.style.width = (100 * score.verified / score.episodes) + "%";
      track.append(bar);
      row.append(title, figure, track);
      publishedTable.append(row);
    }
    byId("train-progress").max = data.train.length;

    function describe(key) {
      if (families[key]) return families[key];
      return String(key).replaceAll("_", " ").replaceAll("-", " ");
    }

    function showDecision() {
      const index = Number(picker.value);
      const frozen = session.test;
      const trial = frozen ? data.test[index] : data.train[index];
      const action = frozen ? frozen.actions[index] : session.trainActions[index];
      const outcome = trial.outcomes[action];
      byId("trial-subject").textContent = describe(trial.family) + " · reported component " + trial.component + " · governing module " + trial.owner;
      const description = [
        ["Reported fixture", JSON.stringify(trial.fixture)],
        ["Expected output", JSON.stringify(trial.expected)],
        ["Observed output", JSON.stringify(trial.actual)],
        ["Declared threshold", String(trial.parameter)],
        ["Chosen edit", edits[action]],
        ["Verdict", outcome.success ? "Verified" : "Rejected"],
        ["Regression checks", outcome.checks + " checked · " + outcome.failures + " failed"],
        ["Action reward", String(outcome.reward)],
      ];
      if (frozen) {
        description.push(["Untrained choice", edits[0] + " · " + (trial.outcomes[0].success ? "verified" : "rejected")]);
      }
      const fields = byId("decision-fields");
      fields.replaceChildren();
      for (const [label, value] of description) {
        const term = document.createElement("dt");
        term.textContent = label;
        const detail = document.createElement("dd");
        detail.textContent = value;
        fields.append(term, detail);
      }
      byId("trial-before").textContent = trial.source;
      byId("trial-after").textContent = outcome.source;
    }

    function populateDecisions() {
      const frozen = session.test;
      const count = frozen ? data.test.length : session.trainActions.length;
      const inspector = byId("trial-inspector");
      inspector.hidden = count === 0;
      if (!count) {
        inspector.open = false;
        return;
      }
      const trials = frozen ? data.test : data.train;
      const options = [];
      for (let i = 0; i < count; i++) {
        const trial = trials[i];
        const action = frozen ? frozen.actions[i] : session.trainActions[i];
        const outcome = trial.outcomes[action];
        options.push(new Option("Seed " + trial.seed + " · " + describe(trial.family) + " · " +
          (outcome.success ? "verified" : "rejected"), String(i)));
      }
      picker.replaceChildren(...options);
      const improved = frozen ? trials.findIndex((trial, i) => trial.outcomes[frozen.actions[i]].success && !trial.outcomes[0].success) : -1;
      picker.value = String(frozen ? Math.max(0, improved) : count - 1);
      byId("trial-summary").textContent = frozen ? "Inspect a held-out decision" : "Inspect a training decision";
      showDecision();
    }

    function render() {
      const completed = session.trainActions.length;
      const frozen = session.test;
      byId("phase").textContent = frozen ? "Frozen for testing" : completed ? "Training" : "Untrained";
      byId("train-count").textContent = completed + " of " + data.train.length + " training episodes";
      byId("train-progress").value = completed;
      batch.disabled = train.disabled = Boolean(frozen) || completed >= data.train.length;
      test.disabled = Boolean(frozen) || !completed;
      reset.disabled = !completed;
      const status = byId("session-status");
      byId("scoreboard").hidden = !frozen;
      if (frozen) {
        status.textContent = "Training stopped after " + completed + " episodes. All three policies faced the same " + data.test.length + " held-out systems.";
        for (const key of ["trained", "untrained", "reference"]) {
          byId(key + "-count").textContent = frozen[key] + " / " + data.test.length;
        }
      } else if (completed) {
        status.textContent = session.verified + " verified during training. " +
          (completed === data.train.length ? "Freeze this policy to see its held-out score." : "Train another batch or freeze this policy for testing.");
      } else {
        status.textContent = "Train a batch to begin. This browser run reserves " + data.test.length + " separate episodes for testing.";
      }
      populateDecisions();
    }

    train.addEventListener("click", () => {
      trainBatch(session, data, batch.value === "all" ? data.train.length : Number(batch.value));
      render();
      if (train.disabled) test.focus({preventScroll: true});
    });
    test.addEventListener("click", () => {
      freezeAndTest(session, data);
      render();
      byId("scores-title").focus({preventScroll: true});
    });
    reset.addEventListener("click", () => {
      session = createSession(data);
      batch.value = "16";
      render();
      train.focus({preventScroll: true});
    });
    picker.addEventListener("change", showDecision);
    byId("download-scorecard").addEventListener("click", () => {
      const test = session.test;
      const report = {
        training_episodes: session.trainActions.length,
        scores: {trained: test.trained, untrained: test.untrained, reference: test.reference, episodes: data.test.length},
        cases: data.test.map((trial, i) => ({
          seed: trial.seed, context: trial.context, action: data.action_labels[test.actions[i]],
          trained: trial.outcomes[test.actions[i]].success, untrained: trial.outcomes[0].success,
          reference: trial.reference.success,
        })),
      };
      downloadJson("patchwork-browser-scorecard.json", report);
    });
    byId("download-policy").addEventListener("click", () => {
      downloadJson("patchwork-policy.json", checkpoint(session, data));
    });
    render();
    byId("training-panel").hidden = false;
  }

  if (window.PATCHWORK_TRAINING) {
    start(window.PATCHWORK_TRAINING);
  } else {
    const script = document.createElement("script");
    script.src = "training-data.js";
    script.onload = () => start(window.PATCHWORK_TRAINING);
    script.onerror = () => { byId("lab-error").hidden = false; };
    document.head.append(script);
  }
})();
