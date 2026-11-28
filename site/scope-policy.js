/* The same two-decision policy as scope_learning.py. Each browser transition
   was exhaustively checked against fresh ScopeEnv instances at publication. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_SCOPE;
  if (!data) return;

  function emptyTable() {
    const row = (size) => Array.from({ length: size }, () => [0, 0]);
    return Object.fromEntries([
      ['probe', row(data.probes.length)],
      ...data.contexts.map((context) => [context, row(data.scopes.length)]),
    ]);
  }

  function create() {
    return {
      episodes: 0,
      trained: emptyTable(), blind: emptyTable(),
      rng: { trained: data.config.policy_seed, blind: data.config.policy_seed },
    };
  }

  function random(model, policy) {
    model.rng[policy] = (Math.imul(model.rng[policy], 1664525) + 1013904223) >>> 0;
    return model.rng[policy] / 4294967296;
  }

  function choose(row, model, name, training) {
    if (training && random(model, name) < data.config.epsilon) {
      return Math.floor(random(model, name) * row.length);
    }
    let best = 0, bestReward = -Infinity;
    row.forEach(([count, sum], index) => {
      const mean = count ? sum / count : 0;
      if (mean > bestReward) {
        best = index;
        bestReward = mean;
      }
    });
    return best;
  }

  function credit(row, choice, cents) {
    row[choice][0] += 1;
    row[choice][1] += cents;
  }

  function episode(record, model, name, training, untrained) {
    const table = model[name] || untrained;
    let probe;
    if (name === 'shared') probe = data.probes.indexOf('skip');
    else if (name === 'reference') probe = data.probes.indexOf('inherited');
    else probe = choose(table.probe, model, name, training);

    // Choose using only the observation returned by this inspection. The
    // evidence-masked control cannot condition its patch on that observation.
    const context = name === 'blind' ? 'unobserved' : record.contexts[probe];
    let edit;
    if (name === 'shared') edit = data.scopes.indexOf('shared');
    else if (name === 'reference') {
      edit = data.scopes.indexOf(context === 'inherited:same' ? 'shared' : 'local');
    } else edit = choose(table[context], model, name, training);
    const [cents, regressions, healthy] = record.repairs[edit];
    if (training) {
      credit(table[context], edit, cents);
      credit(table.probe, probe, cents + record.costs[probe]);
    }
    return { passed: cents > 0, regressions, healthy, inspected: data.probes[probe] !== 'skip' };
  }

  function train(model, count) {
    if (!Number.isSafeInteger(count) || count < 0) throw new RangeError('Choose a nonnegative episode count.');
    const end = Math.min(data.train.length, model.episodes + count);
    while (model.episodes < end) {
      const record = data.train[model.episodes];
      episode(record, model, 'trained', true);
      episode(record, model, 'blind', true);
      model.episodes += 1;
    }
    return model;
  }

  function checkpoint(model) {
    return {
      format: data.format, generator_version: data.generator_version,
      config: { ...data.config },
      training: { split: 'train', episodes: model.episodes, layouts: Math.ceil(model.episodes / 2) },
      policies: JSON.parse(JSON.stringify({ trained: model.trained, blind: model.blind })),
    };
  }

  function test(model) {
    const policies = {};
    const untrained = emptyTable();
    for (const name of ['trained', 'untrained', 'blind', 'shared', 'reference']) {
      const metrics = { pairs: data.test.length / 2, both_repaired: 0, episodes: data.test.length,
        verified: 0, healthy_regressions: 0, healthy_siblings: 0, inspections: 0 };
      let firstPassed = false;
      data.test.forEach((record, index) => {
        const result = episode(record, model, name, false, untrained);
        metrics.verified += Number(result.passed);
        metrics.healthy_regressions += result.regressions;
        metrics.healthy_siblings += result.healthy;
        metrics.inspections += Number(result.inspected);
        if (index % 2 === 0) firstPassed = result.passed;
        else metrics.both_repaired += Number(firstPassed && result.passed);
      });
      policies[name] = metrics;
    }
    return { split: 'test', manifest_sha256: data.test_signature,
      policy_seed: data.config.policy_seed, training_episodes: model.episodes, policies };
  }

  function replay(model) {
    return data.replay_options.map((record) => {
      const probeIndex = choose(model.trained.probe, model, 'trained', false);
      const probe = record.probes[probeIndex];
      const editIndex = choose(model.trained[probe.context], model, 'trained', false);
      const submission = record.submissions[editIndex];
      // The graded patch is identical across inspection histories. Restore the
      // actual citation, remaining budget and step counter for this history.
      const terminal = JSON.parse(JSON.stringify(submission.transition));
      const trace = [], frames = [record.frame];
      const evidence = [];
      if (probe.transition) {
        trace.push(probe.transition);
        frames.push(probe.frame);
        evidence.push(probe.transition.action.component);
      }
      const steps = trace.length + 1;
      terminal.action.evidence = evidence;
      terminal.observation.data.evidence = evidence.slice();
      terminal.observation.remaining = data.config.budget - steps;
      terminal.info.steps = steps;
      trace.push(terminal);
      frames.push(submission.frame);
      const verdict = terminal.observation.data;
      return {
        member: record.member, seed: record.seed, probe: data.probes[probeIndex],
        context: probe.context, scope: verdict.scope, success: verdict.passed,
        healthy_siblings: verdict.healthy_siblings, healthy_regressions: verdict.sibling_regressions,
        steps, inspection_cents: probe.transition ? Math.round(100 * probe.transition.reward) : 0,
        terminal_cents: Math.round(100 * terminal.reward), initial: record.initial, trace, frames,
      };
    });
  }

  root.ScopeStudy = { create, train, test, checkpoint, replay };
})(typeof window !== 'undefined' ? window : globalThis);
