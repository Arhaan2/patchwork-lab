/* Read paired outcomes and the native transcripts from the mixed telemetry pilot. */
(function (root) {
  'use strict';
  const common = typeof module === 'object' && module.exports;
  const reader = common ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = common ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, id, node, num, ratio} = reader;
  const {raw, fields, fixture, source, renderCheck, inspection} = records;
  const arms = {baseline: 'Direction-trained baseline', updated: 'Contract visible', masked: 'Contract masked'};
  const defects = {direction: 'Wrong direction', factor: 'Wrong factor'};
  const families = {mixed: 'Mixed telemetry', telemetry: 'Earlier telemetry', retention: 'Retention'};

  function scoreRows(mixed, agent) {
    const values = (cohort, metric) => Object.keys(arms).map(key => {
      const value = cohort.agents[agent][key][metric];
      return metric === 'pairs' ? ratio(value, cohort.layouts) : num(value);
    });
    return [
      ...Object.entries(defects).map(([key, title]) => [title, ...values(mixed.by_defect[key], 'pairs')]),
      ['All pairs', ...values(mixed, 'pairs')],
      ['Consumer regressions', ...values(mixed, 'consumer_regressions')]
    ];
  }

  function table(parent, title, headers, rows) {
    const section = node('section'), wrap = node('div', null, 'study-table'), el = node('table');
    const head = el.createTHead().insertRow();
    for (const label of headers) {
      const h = node('th', label); h.scope = 'col'; head.append(h);
    }
    const body = el.createTBody();
    for (const [label, ...values] of rows) {
      const row = body.insertRow(), h = node('th', label);
      h.scope = 'row'; row.append(h, ...values.map(v => node('td', v)));
    }
    el.createCaption().textContent = title; el.caption.className = 'sr-only';
    wrap.tabIndex = 0; wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', title);
    wrap.append(el); section.append(node('h3', title), wrap); parent.append(section);
  }

  function eventsFor(replay) {
    if (!replay) return [];
    const events = [{kind: 'batch', hash: '#replay/batch', label: 'Batch report'}];
    replay.localization.checks.forEach((step, i) => events.push({
      kind: 'check', hash: '#replay/check/' + (i + 1), label: 'Group check ' + (i + 1), step
    }));
    events.push({kind: 'select', hash: '#replay/selection', label: 'Selected export'});
    const steps = replay.episodes.updated.trace.filter(s => s.action.type === 'inspect');
    steps.forEach((step, i) => events.push({
      kind: 'inspect', hash: '#replay/inspect/' + (i + 1), label: 'Inspect ' + step.observation.data.kind, index: i
    }));
    events.push({kind: 'failure', hash: '#replay/failure', label: 'Matched repair decisions'},
      {kind: 'grades', hash: '#replay/grades', label: 'Behavioral checks and source'});
    if (replay.control) events.push({kind: 'control', hash: '#replay/control', label: 'Reference repair'});
    if (replay.masked_example) events.push({kind: 'masked', hash: '#replay/masked', label: 'First failure with the contract masked'});
    return events;
  }

  function describeAction(action) {
    if (!action || action.type !== 'submit') return 'No edit submitted';
    if (action.edit === 'factor') return 'Set factor to ' + num(action.factor);
    return {multiply: 'Use multiplication', divide: 'Use division', threshold: 'Change the threshold', bound: 'Change the bound'}[action.edit] || action.edit;
  }

  function actionOf(ep) { return ep.trace.find(s => s.action.type === 'submit')?.action; }

  function decisions(frame, replay) {
    const visible = replay.episodes.updated, pair = replay.pair;
    const descriptor = visible.trace.find(s => s.observation.data.kind === 'descriptor')?.observation.data.contract;
    if (descriptor) {
      frame.append(node('p', descriptor.input_unit + ' → ' + descriptor.output_unit + ' · contract scale ' +
        num(descriptor.fine_per_coarse) + ' · installed scale ' + num(pair.installed_factor), 'contract-line'));
    }
    const grid = node('div', null, 'decision-grid');
    for (const key of Object.keys(arms)) {
      const ep = replay.episodes[key];
      if (!ep) continue;
      const panel = node('section', null, ep.success ? '' : 'failed');
      panel.append(node('h4', arms[key]), node('p', describeAction(actionOf(ep)), 'verdict'));
      if (ep.scope) panel.append(node('p', ep.scope === 'local' ? 'Local override' : 'Shared converter'));
      panel.append(node('p', ratio(ep.grade.checks - ep.grade.failures, ep.grade.checks) +
        ' checks passed · ' + (ep.success ? 'repaired' : 'failed')));
      grid.append(panel);
    }
    frame.append(grid);
    fixture(frame, visible.initial.data);
  }

  function showGrade(frame, ep, title) {
    frame.append(node('h4', title));
    fields(frame, [['Submitted edit', describeAction(actionOf(ep))], ['Scope', ep.scope],
      ['Failed checks', ratio(ep.grade.failures, ep.grade.checks)],
      ['Consumer regressions', num(ep.grade.sibling_regressions)]]);
    source(frame, 'Installed source', ep.grade.source_before);
    if (ep.submitted) source(frame, 'Submitted source', ep.grade.source_after);
    raw(frame, 'Recorded actions and grade', ep.trace);
  }

  function render(frame, event, replay) {
    const search = replay.localization;
    if (event.kind === 'batch') {
      frame.append(node('p', search.clue.label));
      fields(frame, [['Exports', num(search.initial.data.exports.length)], ['Failed exports', search.initial.data.failures]]);
      raw(frame, 'Batch manifest', search.initial);
    } else if (event.kind === 'check') {
      renderCheck(frame, event.step);
    } else if (event.kind === 'select') {
      frame.append(node('p', 'The one-clue locator selected ' + search.export + ' after ' + amount(search.checks.length, 'group check') + '.'));
      fixture(frame, search.selected.observation.data);
      raw(frame, 'Selection and report', search.selected);
    } else if (event.kind === 'inspect') {
      for (const key of ['updated', 'baseline', 'masked']) {
        const ep = replay.episodes[key];
        if (!ep) continue;
        const step = ep.trace.filter(s => s.action.type === 'inspect')[event.index];
        if (!step) continue;
        if (key === 'updated') inspection(frame, step);
        else raw(frame, arms[key] + ' observation', step);
      }
    } else if (event.kind === 'failure') {
      decisions(frame, replay);
    } else if (event.kind === 'grades') {
      for (const key of Object.keys(arms)) {
        if (replay.episodes[key]) showGrade(frame, replay.episodes[key], arms[key]);
      }
    } else if (event.kind === 'control') {
      showGrade(frame, replay.control, 'Unit-aware reference');
    } else if (event.kind === 'masked') {
      const m = replay.masked_example, bad = m.episodes.masked, good = m.episodes.updated;
      frame.append(node('p', 'Layout ' + m.seed + ' · ' + agents[m.agent] + ' agent · system ' + m.member.toUpperCase()));
      fields(frame, [['Reported reading', num(m.reading)], ['Expected whole-unit output', num(m.expected)],
        ['Contract factor', num(m.contract_factor)]]);
      const grid = node('div', null, 'decision-grid');
      for (const [key, measured] of [['updated', good], ['masked', bad]]) {
        const p = node('section', null, measured.success ? '' : 'failed');
        p.append(node('h4', arms[key]), node('p', describeAction(measured.action), 'verdict'),
          node('p', ratio(measured.grade.checks - measured.grade.failures, measured.grade.checks) + ' behavioral checks passed.'));
        grid.append(p);
      }
      frame.append(grid);
      const missed = bad.grade.examples[0];
      if (missed) frame.append(node('p', 'On an additional reading of ' + num(missed.reading) +
        ', the masked repair produced ' + num(missed.actual) + '. The contract required ' + num(missed.expected) + '.'));
      raw(frame, 'Recorded matched decisions and grading examples', m);
    }
  }

  if (common) module.exports = {arms, scoreRows, eventsFor, describeAction};
  if (typeof document === 'undefined' || !root.PATCHWORK_FACTOR) return;
  const {scores, replay} = root.PATCHWORK_FACTOR, mixed = scores.mixed;
  id('manifest').textContent = amount(mixed.layouts, 'fresh layout pair') + '. Both systems in a pair must pass. The visible and masked runs use the same trained checkpoint.';
  for (const [key, label] of Object.entries(agents)) {
    table(id('mixed-tables'), label, ['Defect', 'Baseline', 'Visible', 'Masked'], scoreRows(mixed, key));
  }
  id('ambiguity').textContent = 'On ' + amount(mixed.ambiguous_layouts, 'layout') +
    ', multiple scale factors fit the reported reading. Additional inputs test whether the submitted number works beyond that one reading.';
  const example = mixed.ambiguity_example;
  if (example && example.witness_factors.length >= 2) {
    const other = example.witness_factors.find(factor => factor !== example.contract_factor);
    id('ambiguity').append(' On layout ' + example.seed + ', dividing ' + num(example.reading) +
      ' by either ' + num(example.contract_factor) + ' or ' + num(other) + ' yields ' + num(example.expected) +
      ' after rounding down. The contract specifies ' + num(example.contract_factor) + '.');
  }
  if (replay?.masked_example) {
    const link = node('a', 'Inspect the first masked failure');
    link.href = '#replay/masked';
    id('ambiguity').append(' ', link);
  }
  id('training').textContent = 'Each agent explored direction and numeric scale edits on 128 separate training pairs. The locator, inspection and patch scope policies stayed fixed. Masking removes the unit contract while preserving the observed reading and expected output.';
  id('control').textContent = 'The one-clue locator found ' + ratio(mixed.locator.located, mixed.layouts) + ' exports. The unit-aware reference repaired ' + ratio(mixed.control.pairs, mixed.layouts) + ' pairs.';
  for (const [domain, result] of Object.entries(scores.legacy)) {
    table(id('legacy'), families[domain], ['Agent', 'Baseline pairs', 'Updated pairs', 'Identical transcripts', 'Updated regressions'],
      Object.entries(agents).map(([key, label]) => {
        const x = result.agents[key];
        return [label, ratio(x.baseline.pairs, result.layouts), ratio(x.updated.pairs, result.layouts),
          ratio(x.matched_trajectories, x.baseline.episodes), num(x.updated.consumer_regressions)];
      }));
  }
  if (location.hostname === 'arhaan2.github.io') document.querySelector('[data-record]').href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/factor-v1.json';
  id('scores').hidden = false; id('fallback').hidden = true;
  if (!replay) {
    id('reason').textContent = 'Every evaluated repair passed. No failed episode was recorded.';
    return;
  }
  id('replay-title').textContent = 'First failure · ' + arms[replay.arm];
  id('reason').textContent = families[replay.domain] + ' layout ' + replay.seed + ' · ' + agents[replay.agent] +
    ' agent · system ' + replay.member.toUpperCase() + ' · ' + replay.localization.export;
  reader.startReplay(eventsFor(replay), '#replay/failure', 'first failure', (frame, event) => render(frame, event, replay));
})(typeof window === 'undefined' ? globalThis : window);
