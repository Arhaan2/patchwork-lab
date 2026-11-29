/* Shared reward updates, frozen scoring and replay comparison for the paired studies. */
(function (root) {
  'use strict';
  function createStudy(data, replaySchema) {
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
      function choose(key, reference) {
        let choice;
        if (mode === 'reference') choice = reference;
        else if (learning && random(learning) < epsilon) choice = Math.floor(random(learning) * 2);
        else choice = argmax(table[key].map(mean));
        decisions.push([key, choice]);
        return choice;
      }
      function rank(row, features, reverse) {
        const scores = features.map(feature => {
          if (mode === 'reference') return feature;
          if (reverse) return 1 - feature;
          if (preference !== null) return Number(feature === preference);
          return mean(table[row][feature]);
        });
        const index = argmax(scores);
        decisions.push([row, features[index]]);
        return index;
      }
      return {
        select(features, manifest) {
          if (manifest && mode === 'masked_manifest') features = features.map(() => 0);
          return rank('link', features, manifest && mode === 'wrong_route');
        },
        consumer(features) {
          if (mode === 'masked_relationship') features = features.map(() => 0);
          return rank('consumer', features, false);
        },
        patch(ownerCue, editCue) {
          let owner;
          if (mode === 'always_shared') owner = 0;
          else if (mode === 'always_local') owner = 1;
          else if (mode === 'masked_contract') owner = choose('owner:unknown');
          else owner = choose(ownerCue ? 'owner:different' : 'owner:same', ownerCue);
          return [owner, choose(editCue ? 'edit:max' : 'edit:min', editCue)];
        },
        handler(schema, low, high) {
          if (mode === 'always_preferred') return 0;
          const missing = mode === 'masked_schema' || mode === 'masked_range';
          const compatible = !missing && low <= schema && schema <= high;
          const context = missing ? 'unknown' : (compatible ? 'inside' : 'outside');
          if (mode === 'reference') return Number(!compatible);
          return choose('handler:' + context);
        },
        rule(profile, fields, keys) {
          if (mode === 'masked_profile') profile = null;
          if (mode === 'masked_fields') fields = null;
          const missing = profile === null || fields === null;
          const matched = !missing && fields.some(([p, field]) => p === profile && field === 'retention');
          const context = missing ? 'unknown' : (matched ? 'present' : 'absent');
          const choice = mode === 'always_default' ? 0 : choose('rule:' + context, Number(matched));
          const key = choice ? (profile ?? keys.find(k => k !== 'default')) : 'default';
          return {matched: missing ? null : matched, rule: choice ? 'profile' : 'default', key};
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
      const [rootId, member, matrix, repairClass, activeHandler, activeRule, contractDays] = row;
      let node = data.nodes[rootId], ownerCue, schema, profile, target, editCue, prefix = true;
      const route = [], first = [];
      while (node[0] !== -1) {
        let index, match, links;
        if (node[0] === -6) {
          [, editCue, match, ...links] = node;
          index = agent.consumer(links.map((_, i) => Number(i === match)));
        } else if (node[0] === -5) {
          // Values encode each displayed link's profile and whether its table entry is retention.
          const [, entries, ...sources] = node;
          const keys = entries.map(entry => entry < 0 ? 'default' : data.profiles[Math.floor(entry / 2)]);
          const fields = keys.map((key, i) => [key, entries[i] % 2 === 1 ? 'retention' : 'compression']);
          index = keys.indexOf(agent.rule(profile, fields, keys).key);
          match = fields.some(([p, f]) => p === profile && f === 'retention')
            ? keys.indexOf(profile) : keys.indexOf('default');
          links = sources;
        } else if (node[0] === -2) {
          const [, low, high, preferred, ...sources] = node;
          const role = agent.handler(schema, low, high);
          index = role === 0 ? preferred : 1 - preferred;
          match = low <= schema && schema <= high ? preferred : 1 - preferred;
          links = sources;
        } else {
          if (node[0] === -7) {
            let slot;
            [, match, slot, ...links] = node;
            target = contractDays[slot];
          } else if (node[0] === -4) {
            let profileIndex;
            [, match, profileIndex, ...links] = node;
            profile = data.profiles[profileIndex];
          } else if (node[0] === -3) {
            [, match, schema, ...links] = node;
          } else {
            let cue;
            [match, cue, ...links] = node;
            if (cue >= 0) ownerCue = cue;
          }
          index = agent.select(links.map((_, i) => Number(i === match)), route.length === 1);
        }
        route.push(index);
        prefix = prefix && index === match;
        first.push(prefix);
        node = data.nodes[links[index]];
      }
      if (data.consumer_contract) ownerCue = Number(contractDays[node[1]] !== target);
      else editCue = node[1];
      const [owner, edit] = agent.patch(ownerCue, editCue);
      const [behavior, rightOwner, rightEdit, regressions, checked, passed] = data.grades[matrix][owner*2+edit];
      return {route, first, member, repairClass, activeHandler, activeRule, owner, rightOwner, rightEdit, regressions, checked, passed,
        prefix, success: prefix && Boolean(behavior)};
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
        first_choice_correct: data.levels.map(() => 0), per_class: perClass, per_member: perMember};
      if (data.handlers) {
        score.handler_correct = 0;
        score.per_handler = Object.fromEntries(data.handlers.map(h => [h, {...bucket(), handler_correct: 0}]));
      }
      if (data.rules) {
        score.rule_correct = 0;
        score.per_rule = Object.fromEntries(data.rules.map(r => [r, {...bucket(), rule_correct: 0}]));
      }
      if (data.consumer_contract) {
        Object.assign(score, {consumer_correct:0, consumers_checked:0, consumers_passed:0, paired_scope_divergences:0});
      }
      rows.forEach((r, i) => {
        if (data.handlers) {
          const byHandler = score.per_handler[data.handlers[r.activeHandler]];
          byHandler.episodes++;
          byHandler.full_repairs += Number(r.success);
          const correct = Number(r.first[5]);
          byHandler.handler_correct += correct;
          score.handler_correct += correct;
        }
        if (data.rules) {
          const byRule = score.per_rule[data.rules[r.activeRule]];
          byRule.episodes++;
          byRule.full_repairs += Number(r.success);
          byRule.rule_correct += Number(r.first[6]);
          score.rule_correct += Number(r.first[6]);
        }
        if (data.consumer_contract) {
          score.consumer_correct += Number(r.first[7]);
          score.consumers_checked += r.checked;
          score.consumers_passed += r.passed;
          if (i % 2) score.paired_scope_divergences += Number(r.owner !== rows[i-1].owner);
        }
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

    function replayMember(agent, member) {
      const fixture = data.fixture, specimen = fixture.members[member];
      const initial = clone(specimen.initial), report = initial.data;
      const route = [], trace = [];
      let record = report, binding, configuration, manifest, handler, rule, source, prefix = 0;
      while (record.links.length) {
        const registry = record.kind === 'registry';
        let index, correct, decision;
        if (registry) {
          const schema = configuration.export_schema;
          const low = record.preferred_min, high = record.preferred_max;
          const compatible = low <= schema && schema <= high;
          handler = data.handlers[agent.handler(schema, low, high)];
          index = record.links.findIndex(link => link.key === handler);
          correct = handler === (compatible ? 'preferred' : 'fallback');
          decision = {configuration:configuration.component, export_schema:schema, registry:record.component,
            preferred_min:low, preferred_max:high, compatible, handler};
        } else if (record.kind === 'handler') {
          const fields = record.profile_fields.map(row => [row.profile, row.field]);
          const lookup = agent.rule(manifest.export_profile, fields, record.links.map(link => link.key));
          rule = lookup.rule;
          const key = lookup.key;
          index = record.links.findIndex(link => link.key === key);
          correct = key === (lookup.matched ? manifest.export_profile : 'default');
          decision = {manifest:manifest.component, export_profile:manifest.export_profile,
            handler_record:record.component, matched:lookup.matched, rule};
        } else if (record.kind === 'source') {
          source = record;
          const inherited = record.links.map(link => Number(link.effective_rule === record.component));
          index = agent.consumer(inherited);
          correct = Boolean(inherited[index]);
          decision = {rule_record:record.component, effective_rule:record.links[index].effective_rule};
        } else {
          const features = record.links.map(link => Number(link.key === record.selector));
          index = agent.select(features, record.kind === 'manifest');
          correct = Boolean(features[index]);
        }
        const component = record.links[index].component;
        if (prefix === route.length && correct) prefix++;
        const next = clone(fixture.records[component]);
        if (component === fixture.manifest) next.selector = specimen.selector;
        if (component === fixture.registry && specimen.registry_range) Object.assign(next, specimen.registry_range);
        if (component === fixture.handler_record && specimen.profile_fields) next.profile_fields = clone(specimen.profile_fields);
        if (component === fixture.consumer_record) next.expected = specimen.consumer_expected;
        route.push(component);
        const step = route.length;
        trace.push({action: {type:'inspect', component}, reward:-0.01, terminated:false, truncated:false,
          observation:{data:next, event:'inspection', remaining:data.config.budget-step},
          info:{steps:step, budget:data.config.budget, success:false},
          decision:{level:step, selector_name:record.selector_name, selector:record.selector,
            candidates:record.links, component, ...decision}});
        if (next.candidates) binding = next;
        if (next.kind === 'configuration') configuration = next;
        if (next.kind === 'manifest') manifest = next;
        record = next;
      }
      const contract = data.consumer_contract ? record.expected : binding.sibling_expected;
      const [owner, change] = agent.patch(Number(contract !== report.expected), Number((source || record).operation === 'max'));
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
        ...(data.handlers ? {handler, active_handler:grade.active_handler, handler_correct:grade.handler_first_correct} : {}),
        ...(data.rules ? {rule, active_rule:grade.active_rule, rule_correct:grade.rule_first_correct} : {}),
        ...(data.consumer_contract ? {consumer_correct:grade.consumer_first_correct, consumers_checked:grade.siblings,
          consumers_passed:grade.siblings_passed} : {}),
        repair_class:scopes[grade.scope_correct ? owner : 1-owner]+'-'+edits[grade.edit_correct ? change : 1-change]};
    }

    function replay(model) {
      const members = data.members.map(member => replayMember(investigator(model.policy, 'trained', null), member));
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
      return {schema:replaySchema, seed:data.fixture.seed, members,
        divergence:{observation,action}};
    }

    return {create, train, test, checkpoint, replay};
  }
  root.createPairedStudy = createStudy;
  if (typeof module !== 'undefined') module.exports = createStudy;
})(typeof window === 'undefined' ? globalThis : window);
