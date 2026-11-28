/* The trained table and observable cues mirror trace_learning.py. Grading data
   comes from the Python environment for each layout and each possible patch. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_TRACE;
  if (!data) return;

  function empty() {
    return Object.fromEntries(Object.entries(data.rows).map(([key, n]) =>
      [key, Array.from({length: n}, () => [0, 0])]));
  }

  function create() {
    return { episodes: 0, policy: empty(), rng: data.config.policy_seed };
  }

  function random(model) {
    model.rng = (Math.imul(1664525, model.rng) + 1013904223) >>> 0;
    return model.rng / 4294967296;
  }

  function greedy(row) {
    let best = 0, value = -Infinity;
    row.forEach(([visits, total], index) => {
      const mean = visits ? total / visits : 0;
      if (mean > value) { best = index; value = mean; }
    });
    return best;
  }

  function episode(record, model, table, mode, learning) {
    const choices = [];
    function choose(key, reference) {
      const row = table[key];
      let index;
      if (mode === 'reference') index = reference;
      else if (learning && random(model) < (model.episodes < data.config.warmup ? 1 : data.config.epsilon)) {
        index = Math.floor(random(model) * row.length);
      } else index = greedy(row);
      choices.push([key, index]);
      return index;
    }
    const archive = choose('export', 0), audit = choose('configuration', 0);
    const plan = choose('records', 2);
    const available = data.config.budget - 3 - archive - audit;
    const inspected = data.plans[plan].slice(0, available);
    const ownerCue = inspected.includes('sibling') && mode !== 'no_owner_evidence' ? record.sibling : 'unread';
    const editCue = inspected.includes('source') && mode !== 'no_source_evidence' ? record.source : 'unread';
    const owner = choose('owner:' + ownerCue, Number(ownerCue === 'different'));
    const edit = choose('edit:' + editCue, Number(editCue === 'max'));
    const complete = inspected.includes('sibling') && inspected.includes('source');
    const [behavior, wrongOwner, wrongEdit, regressions] = record.repairs[2 * owner + edit];
    const terminal = complete ? behavior : -100;
    const total = terminal - (2 + archive + audit + inspected.length);
    if (learning) {
      choices.forEach(([key, idx], stage) => {
        table[key][idx][0]++;
        table[key][idx][1] += stage < 3 ? total : terminal;
      });
    }
    return { decisions: choices.map(c => c[1]), success: terminal > 0,
      wrong_owner: wrongOwner, wrong_edit: wrongEdit, unsupported_evidence: Number(!complete),
      healthy_siblings: record.healthy, healthy_regressions: regressions };
  }

  function train(model, count) {
    if (!Number.isSafeInteger(count) || count < 0) throw new RangeError('Episode count must be nonnegative.');
    const end = Math.min(model.episodes + count, data.train.length);
    while (model.episodes < end) {
      episode(data.records[data.train[model.episodes]], model, model.policy, 'trained', true);
      model.episodes++;
    }
    return model;
  }

  function checkpoint(model) {
    return {format: data.format, generator_version: data.generator_version, config: {...data.config},
      training: {episodes: model.episodes, layouts: Math.ceil(model.episodes/4), split: 'train'},
      policy: JSON.parse(JSON.stringify(model.policy))};
  }

  function test(model) {
    const policies = {};
    for (const mode of data.modes) {
      const table = mode === 'untrained' ? empty() : model.policy;
      const perCase = Object.fromEntries(data.members.map(k => [k, {episodes: 0, verified: 0}]));
      const totals = {layouts: data.test.length/4, all_four: 0, episodes: data.test.length,
        verified: 0, wrong_owner: 0, wrong_edit: 0, unsupported_evidence: 0, healthy_siblings: 0,
        healthy_regressions: 0, per_case: perCase};
      let quartet = true;
      data.test.forEach((recordId, index) => {
        const record = data.records[recordId];
        const result = episode(record, model, table, mode, false);
        const verified = Number(result.success);
        totals.verified += verified;
        for (const key of ['wrong_owner', 'wrong_edit', 'unsupported_evidence', 'healthy_siblings', 'healthy_regressions']) {
          totals[key] += result[key];
        }
        perCase[record.member].episodes++;
        perCase[record.member].verified += verified;
        quartet = quartet && result.success;
        if (index % 4 === 3) { totals.all_four += Number(quartet); quartet = true; }
      });
      policies[mode] = totals;
    }
    return {split: 'test', manifest_sha256: data.test_signature,
      policy_seed: data.config.policy_seed, training_episodes: model.episodes, policies};
  }

  function replay(model) {
    const catalog = data.replay_options;
    function unpack(value) {
      if (!Array.isArray(value)) return value;
      const [object, items] = catalog.pool[value[0]];
      return object ? Object.fromEntries(items.map(([key, entry]) => [key, unpack(entry)])) : items.map(unpack);
    }
    return catalog.groups.map(({record, paths}) => {
      const {decisions} = episode(record, model, model.policy, 'trained', false);
      const cardinalities = [2, 2, data.plans.length, 2, 2];
      const index = decisions.reduce((partial, action, i) => partial*cardinalities[i] + action, 0);
      return unpack([paths[index]]);
    });
  }

  root.TraceStudy = {create, train, checkpoint, test, replay};
})(typeof window === 'undefined' ? globalThis : window);
