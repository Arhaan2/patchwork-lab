/* Read the paired contract investigation directly from the released episodes. */
(function (root) {
  'use strict';
  const common = typeof module === 'object' && module.exports;
  const reader = common ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = common ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, num, ratio, id, node} = reader;
  const {renderCheck, raw, source, inspection} = records;
  const arms = {baseline: 'Before training', updated: 'After training'};
  const domains = {mixed: 'Direction and scale', telemetry: 'Telemetry direction', retention: 'Retention'};
  const members = ['a', 'b'];
  const cols = [
    ['identified', 'Inspected governing contract'], ['cited', 'Cited governing contract'],
    ['behavioral_passes', 'Passed behavioral checks'], ['verified', 'Verified with citation'],
    ['consumer_regressions', 'Healthy consumer regressions']
  ];

  function table(parent, title, headings, rows) {
    const wrap = node('div', null, 'study-table'), t = node('table');
    t.createCaption().textContent = title;
    t.caption.className = 'sr-only';
    const head = t.createTHead().insertRow();
    for (const label of headings) {
      const th = node('th', label); th.scope = 'col'; head.append(th);
    }
    const body = t.createTBody();
    for (const [name, ...values] of rows) {
      const row = body.insertRow(), th = node('th', name); th.scope = 'row';
      row.append(th, ...values.map(x => node('td', x)));
    }
    wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', title);
    wrap.append(t); parent.append(node('h3', title), wrap);
  }

  function eventsFor(replay) {
    if (!replay) return [];
    const events = [{kind: 'batch', hash: '#replay/batch', label: 'Batch report'}];
    replay.localization.checks.forEach((step, i) => events.push({
      kind: 'check', hash: '#replay/check/' + (i + 1), label: 'Group check ' + (i + 1), step
    }));
    events.push({kind: 'selection', hash: '#replay/selection', label: 'Selected export'});
    const steps = replay.members.a.updated.trace.filter(s => s.action.type === 'inspect');
    for (const [i, step] of steps.entries()) {
      if (['consumer','unit_contract'].includes(step.observation.data.kind)) continue;
      events.push({kind: 'inspect', hash: '#replay/inspect/' + (i + 1), label: 'Inspect ' + step.observation.data.kind, index: i});
    }
    events.push({kind: 'split', hash: '#replay/split', label: 'Where the contracts diverge'},
      {kind: 'decisions', hash: '#replay/failure', label: 'Compare submitted repairs'},
      {kind: 'grades', hash: '#replay/grades', label: 'Behavioral checks and edited source'},
      {kind: 'reference', hash: '#replay/reference', label: 'Public reference repair'});
    return events;
  }

  function scoreRows(armsForAgent) {
    return cols.map(([key, label]) => [label, ...Object.keys(arms).map(arm => {
      const run = armsForAgent[arm];
      return key === 'consumer_regressions' ? num(run[key]) : ratio(run[key], run.episodes);
    })]);
  }

  function pair(frame, replay, renderMember) {
    const grid = node('div', null, 'schema-pair');
    for (const m of members) {
      const card = node('section');
      card.append(node('h4', 'System ' + m.toUpperCase()));
      renderMember(card, replay.decisions[m], replay.members[m]);
      grid.append(card);
    }
    frame.append(grid);
  }

  function showSplit(frame, r) {
    frame.append(node('p', 'Both systems receive ' + amount(r.reading, 'byte') + ', expect ' + amount(r.expected, 'block') +
      ' and start with the same divisor of ' + num(r.installed_factor) + '. The active schema selects a different contract in each system.'));
    pair(frame, r, (card, d, episodes) => {
      const path = node('ol', null, 'schema-path');
      const scope = episodes.updated.scope === 'local' ? 'Local override' : 'Shared converter';
      for (const [label, value] of [['Consumer schema', d.active_schema], ['Governing contract', d.expected_contract],
        ['Agent citation', d.updated.citation || 'None submitted'], [scope, d.updated.factor == null ? 'No factor submitted' : 'Divide by ' + num(d.updated.factor)]]) {
        const li = node('li'); li.append(node('small', label), node('code', value)); path.append(li);
      }
      const witness = d.updated.boundary;
      card.append(path, node('p', amount(witness.reading, 'byte') + ' → ' + amount(witness.expected, 'block'), 'witness'));
    });
    raw(frame, 'Registered schema references', r.decisions.a.options);
    for (const m of members) {
      const steps = r.members[m].updated.trace.filter(s => ['consumer','unit_contract'].includes(s.observation.data.kind));
      raw(frame, 'System ' + m.toUpperCase() + ' schema and contract observations', steps);
    }
  }

  function showDecisions(frame, r) {
    const descriptor = r.members.a.baseline.trace.find(s => s.observation.data.kind === 'descriptor');
    frame.append(node('p', 'The common descriptor gives a default divisor of ' + num(descriptor.observation.data.contract.fine_per_coarse) +
      '. Each consumer names the schema that governs its export.'));
    const link = node('a', 'Follow the two schema references'); link.href = '#replay/split'; frame.append(link);
    pair(frame, r, (card, d, episodes) => {
      card.append(node('p', 'Required divisor · ' + num(d.expected_factor)));
      for (const [arm, name] of Object.entries(arms)) {
        const choice = d[arm], ep = episodes[arm], w = choice.boundary;
        card.append(node('h5', name), node('p', (choice.factor == null ? 'No factor submitted' : 'Divisor ' + num(choice.factor)) +
          (ep.scope ? ' · ' + (ep.scope === 'local' ? 'local override' : 'shared converter') : '')),
          node('p', 'Citation · ' + (choice.citation || 'none submitted')),
          node('p', 'On ' + num(w.reading) + ' bytes · observed ' + (w.actual == null ? 'unavailable' : num(w.actual)) + ', expected ' + num(w.expected)),
          node('p', (choice.behavioral_passed ? 'Behavior passed' : 'Behavior failed') + ' · ' + (choice.passed ? 'repair verified' : 'repair failed')));
      }
    });
  }

  function render(frame, event, r) {
    const search = r.localization;
    if (event.kind === 'batch') {
      frame.append(node('p', search.clue.label)); raw(frame, 'Recorded batch report', search.initial);
    } else if (event.kind === 'check') renderCheck(frame, event.step);
    else if (event.kind === 'selection') {
      frame.append(node('p', 'The locator selected ' + search.export + ' after ' + num(search.checks.length) + ' group checks.'));
      raw(frame, 'Selected export and incident', search.selected);
    } else if (event.kind === 'inspect') {
      const step = member => r.members[member].updated.trace.filter(s => s.action.type === 'inspect')[event.index];
      inspection(frame, step('a')); raw(frame, 'System B observation', step('b'));
    } else if (event.kind === 'split') showSplit(frame, r);
    else if (event.kind === 'decisions') showDecisions(frame, r);
    else {
      for (const m of members) {
        const episodes = r.members[m];
        for (const [arm, title] of Object.entries(event.kind === 'reference' ? {control: 'Public reference'} : arms)) {
          const ep = episodes[arm], grade = ep.grade;
          frame.append(node('h4', 'System ' + m.toUpperCase() + ' · ' + title),
            node('p', ratio(grade.checks - grade.failures, grade.checks) + ' behavioral checks passed · ' +
              num(grade.sibling_regressions) + ' healthy consumer regressions.'));
          source(frame, 'Installed source', grade.source_before);
          source(frame, 'Submitted source', grade.source_after);
          raw(frame, 'Recorded actions and grade', ep.trace);
        }
      }
    }
  }

  if (common) module.exports = {eventsFor, scoreRows};
  if (typeof document === 'undefined' || !root.PATCHWORK_GOVERNING) return;
  const {scores, replay, config} = root.PATCHWORK_GOVERNING;
  const study = scores.governing;
  id('cohort').textContent = 'Both members of each of the ' + num(study.layouts) +
    ' fresh pairs must pass. Each agent used the same one-clue locator.';
  for (const [key, label] of Object.entries(agents)) {
    const measured = study.agents[key], panel = node('section');
    panel.append(node('h3', label + ' agent'), node('strong', ratio(measured.updated.pairs, study.layouts)),
      node('p', 'pairs repaired after training'), node('small', ratio(measured.baseline.pairs, study.layouts) + ' before training'));
    id('pair-figures').append(panel);
    table(id('breakdown'), label, ['Measure', ...Object.values(arms)], scoreRows(measured));
  }
  id('conditions').textContent = 'Each agent trained its contract selection on layouts ' + config.training_seed_range.join('–') +
    ' and was tested on layouts ' + config.test_seed_range.join('–') + '. Each layout allows ' + num(config.group_budget) +
    ' group checks and ' + num(config.repair_budget) + ' repair actions.';
  id('reference').textContent = 'The locator found ' + ratio(study.locator.located, study.layouts) +
    ' failing exports. The longest search across ' + num(study.locator.exports_verified) + ' possible targets took ' +
    num(study.locator.max_possible_checks) + ' checks. The public reference repaired ' + ratio(study.control.pairs, study.layouts) + ' pairs.';
  for (const [domain, result] of Object.entries(scores.legacy)) {
    table(id('legacy'), domains[domain], ['Agent', 'Pairs repaired', 'Identical transcripts', 'Consumer regressions'],
      Object.entries(agents).map(([key, label]) => {
        const a = result.agents[key]; return [label, ratio(a.pairs, result.layouts), ratio(a.archived_transcripts, result.layouts * 2), num(a.consumer_regressions)];
      }));
  }
  if (location.hostname === 'arhaan2.github.io') document.querySelector('[data-record]').href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/governing-v1.json';
  id('fallback').hidden = true; id('scores').hidden = false;
  if (!replay) return;
  const failed = Boolean(scores.first_failure);
  id('replay-title').textContent = failed ? 'First failed repair' : 'Matched repair decisions';
  id('reason').textContent = 'Layout ' + replay.seed + ' · ' + agents[replay.agent] + ' agent' +
    (failed ? ' · system ' + replay.member.toUpperCase() + ' · ' + arms[replay.arm].toLowerCase() : '');
  reader.startReplay(eventsFor(replay), failed ? '#replay/failure' : '#replay/split', failed ? 'first failure' : 'paired decision',
    (frame, event) => render(frame, event, replay));
})(typeof window === 'undefined' ? globalThis : window);
