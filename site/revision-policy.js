/* Offline execution of the same visible-key ranker used in revision_learning.py.
   Course nodes intern equal, ordered observations across layouts. Replay uses
   the original record IDs, text and grades captured by the Python simulator. */
(function (root) {
  'use strict';
  const data = root.PATCHWORK_REVISION;
  if (!data) return;
  const scopes = ['shared', 'local'];
  const edits = ['threshold', 'bound'];
  const clone = value => JSON.parse(JSON.stringify(value));

  function empty() {
    return Object.fromEntries(data.rows.map(key => [key, [[0, 0], [0, 0]]]));
  }

  function create() {
    return {episodes: 0, rng: data.config.policy_seed, policy: empty()};
  }

  function random(model) {
    model.rng = (Math.imul(1664525, model.rng) + 1013904223) >>> 0;
    return model.rng / 4294967296;
  }

  function mean([count, sum]) {
    return count ? sum / count : 0;
  }

  function argmax(scores) {
    return scores.indexOf(Math.max(...scores));
  }

  function investigator(table, mode, learning) {
    const epsilon = learning && learning.episodes < data.config.warmup ? 1 : data.config.epsilon;
    const preference = learning && random(learning) < epsilon ? Math.floor(random(learning)*2) : null;
    const decisions = [];
    return {
      select(features, manifest) {
        if (manifest && mode === 'masked_manifest') features = features.map(() => 0);
        const scores = features.map(feature => {
          if (mode === 'reference') return feature;
          if (manifest && mode === 'wrong_route') return 1 - feature;
          if (preference !== null) return Number(feature === preference);
          return mean(table.link[feature]);
        });
        const index = argmax(scores);
        decisions.push(['link', features[index]]);
        return index;
      },
      patch(ownerCue, editCue) {
        return [[ownerCue ? 'owner:different' : 'owner:same', ownerCue],
                [editCue ? 'edit:max' : 'edit:min', editCue]].map(([key, reference]) => {
          let choice;
          if (mode === 'reference') choice = reference;
          else if (learning && random(learning) < epsilon) choice = Math.floor(random(learning)*2);
          else choice = argmax(table[key].map(mean));
          decisions.push([key, choice]);
          return choice;
        });
      },
      credit(reward) {
        for (const [key, index] of decisions) {
          table[key][index][0]++;
          table[key][index][1] += reward;
        }
      }
    };
  }

  function episode(row, agent) {
    const [rootId, member, matrix, repairClass] = row;
    let node = data.nodes[rootId], ownerCue, prefix = true;
    const route = [], first = [];
    while (node.length > 2) {
      const [match, cue, ...links] = node;
      if (cue >= 0) ownerCue = cue;
      const index = agent.select(links.map((_, i) => Number(i === match)), route.length === 1);
      route.push(index);
      prefix = prefix && index === match;
      first.push(prefix);
      node = data.nodes[links[index]];
    }
    const [owner, edit] = agent.patch(ownerCue, node[1]);
    const [behavior, rightOwner, rightEdit, regressions] = data.grades[matrix][owner*2+edit];
    const success = prefix && Boolean(behavior);
    return {route, first, member, repairClass, rightOwner, rightEdit, regressions, prefix, success};
  }

  function train(model, count) {
    if (!Number.isSafeInteger(count) || count < 0) throw new RangeError('Expected a nonnegative episode count.');
    const end = Math.min(data.train.length, model.episodes + count);
    while (model.episodes < end) {
      const agent = investigator(model.policy, 'trained', model);
      const outcome = episode(data.train[model.episodes], agent);
      agent.credit(outcome.success ? 1 : -1);
      model.episodes++;
    }
    return model;
  }

  function checkpoint(model) {
    return {format: data.format, config: {...data.config}, policy: clone(model.policy),
      training: {episodes: model.episodes, layouts: Math.ceil(model.episodes/2), split: 'train'}};
  }

  function tally(rows) {
    const bucket = () => ({episodes: 0, full_repairs: 0});
    const perClass = {}, perMember = {};
    for (const s of scopes) for (const e of edits) perClass[s+'-'+e] = bucket();
    for (const m of data.members) perMember[m] = bucket();
    const score = {layouts: rows.length/2, episodes: rows.length, full_repairs: 0,
      both_repaired: 0, paired_divergences: 0, both_routes_correct: 0, route_correct: 0,
      owner_correct: 0, edit_correct: 0, sibling_regressions: 0, patch_correct: 0,
      first_choice_correct: [0,0,0,0,0], per_class: perClass, per_member: perMember};
    rows.forEach((r, i) => {
      const key = scopes[Math.floor(r.repairClass/2)]+'-'+edits[r.repairClass%2];
      for (const breakdown of [perClass[key], perMember[data.members[r.member]]]) {
        breakdown.episodes++; breakdown.full_repairs += Number(r.success);
      }
      score.full_repairs += Number(r.success);
      score.route_correct += Number(r.prefix);
      score.owner_correct += r.rightOwner;
      score.edit_correct += r.rightEdit;
      score.patch_correct += Number(r.rightOwner && r.rightEdit);
      score.sibling_regressions += r.regressions;
      r.first.forEach((correct, level) => { score.first_choice_correct[level] += Number(correct); });
      if (i % 2) {
        const other = rows[i-1];
        score.both_repaired += Number(other.success && r.success);
        score.both_routes_correct += Number(other.prefix && r.prefix);
        score.paired_divergences += Number(other.route.some((v, j) => v !== r.route[j]));
      }
    });
    return score;
  }

  function test(model) {
    const policies = {};
    for (const mode of data.modes) {
      const table = mode === 'untrained' ? empty() : model.policy;
      policies[mode] = tally(data.test.map(row => episode(row, investigator(table, mode, null))));
    }
    return {split:'test', manifest_sha256:data.published.manifest_sha256,
      layout_signatures:clone(data.published.layout_signatures), policy_seed:data.config.policy_seed,
      training_episodes:model.episodes, policies, summary:policies.trained};
  }

  function replayMember(model, member) {
    const fixture = data.fixture, specimen = fixture.members[member];
    const initial = clone(specimen.initial), report = initial.data;
    const agent = investigator(model.policy, 'trained', null);
    const route = [], trace = [];
    let record = report, binding, prefix = 0;
    while (record.links.length) {
      const features = record.links.map(link => Number(link.key === record.selector));
      const index = agent.select(features, record.kind === 'manifest');
      const component = record.links[index].component;
      if (prefix === route.length && features[index]) prefix++;
      const next = clone(fixture.records[component]);
      if (component === fixture.manifest) next.selector = specimen.selector;
      route.push(component);
      const step = route.length;
      trace.push({action: {type:'inspect', component}, reward:-0.01, terminated:false, truncated:false,
        observation:{data:next, event:'inspection', remaining:data.config.budget-step},
        info:{steps:step, budget:data.config.budget, success:false},
        decision:{level:step, selector_name:record.selector_name, selector:record.selector,
          candidates:record.links, component}});
      if (next.candidates) binding = next;
      record = next;
    }
    const [owner, change] = agent.patch(Number(binding.sibling_expected !== report.expected), Number(record.operation === 'max'));
    const scope = scopes[owner], edit = edits[change], component = binding.candidates[scope];
    const grade = clone(specimen.grades[prefix][owner*2+change]);
    grade.evidence = [...route];
    grade.first_choices = [...route];
    const action = {type:'submit', component, edit, evidence:[...route]};
    const step = route.length+1;
    trace.push({action, observation:{event:'submission', remaining:data.config.budget-step, data:grade},
      info:{steps:step, budget:data.config.budget, success:grade.passed}, reward:grade.passed ? 1 : -1,
      terminated:true, truncated:false, decision:{scope,edit}});
    return {member,seed:fixture.seed,initial,trace,route,scope,edit,success:grade.passed,
      route_correct:grade.evidence_complete,owner_correct:grade.scope_correct,edit_correct:grade.edit_correct,
      first_choice_correct:grade.first_choice_correct, sibling_regressions:grade.sibling_regressions,
      repair_class:scopes[grade.scope_correct ? owner : 1-owner]+'-'+edits[grade.edit_correct ? change : 1-change]};
  }

  function replay(model) {
    const members = data.members.map(member => replayMember(model,member));
    const [first,second] = members;
    let observation = null, action = null;
    const a = [first.initial, ...first.trace.slice(0,-1).map(t => t.observation)];
    const b = [second.initial, ...second.trace.slice(0,-1).map(t => t.observation)];
    for (let i=0; i<a.length; i++) {
      const left=a[i].data, right=b[i].data;
      const field = ['selector','component',...Object.keys(left)].find(k =>
        JSON.stringify(left[k]) !== JSON.stringify(right[k]));
      if (field !== undefined) {
        observation = {level:i, field:field === 'selector' ? left.selector_name : field,
          key:field, values:[left[field],right[field]]};
        break;
      }
    }
    for (let i=0; i<first.trace.length; i++) {
      const left=first.trace[i].action, right=second.trace[i].action;
      if (JSON.stringify(left) !== JSON.stringify(right)) {
        action = {level:i+1, values:[left.component,right.component]};
        break;
      }
    }
    return {schema:'patchwork-revision-replay-v1', seed:data.fixture.seed, members,
      divergence:{observation,action}};
  }

  root.RevisionStudy = {create, train, test, checkpoint, replay};
})(typeof window === 'undefined' ? globalThis : window);
