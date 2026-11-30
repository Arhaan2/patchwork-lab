/* Matched frozen and edit-trained repair decisions on the same public episode. */
(function (root) {
  'use strict';
  const commonJS = typeof module === 'object' && module.exports;
  const reader = commonJS ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = commonJS ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, id, node, num, ratio} = reader;
  const {raw, fields, fixture, source, renderCheck, inspection} = records;
  const arms = {baseline: 'Frozen baseline', updated: 'Edit-trained'};
  const families = {telemetry: 'Telemetry', retention: 'Retention'};

  function scoreRows(domain) {
    return Object.entries(agents).map(([key, name]) => {
      const runs = domain.agents[key];
      return {name, rows: [
        [name, ...Object.keys(arms).map(k => ratio(runs[k].pairs, domain.layouts))],
        ['Consumer regressions', ...Object.keys(arms).map(k => num(runs[k].consumer_regressions))]
      ]};
    });
  }

  function eventsFor(replay) {
    if (!replay) return [];
    const events = [{kind: 'batch', hash: '#replay/batch', label: 'Batch report'}];
    replay.localization.checks.forEach((step, i) => events.push({
      kind: 'check', hash: '#replay/check/' + (i + 1), label: 'Group check ' + (i + 1), step
    }));
    events.push({kind: 'selection', hash: '#replay/selection', label: 'Export selection'});
    const paths = Object.fromEntries(Object.entries(replay.episodes).map(([arm, ep]) =>
      [arm, ep.trace.filter(step => step.action.type === 'inspect')]));
    for (let i = 0; i < Math.max(paths.baseline.length, paths.updated.length); i++) {
      const steps = {baseline: paths.baseline[i], updated: paths.updated[i]};
      const record = (steps.baseline || steps.updated).observation.data.kind;
      events.push({kind: 'inspect', hash: '#replay/inspect/' + (i + 1), label: 'Inspect ' + record, steps});
    }
    events.push({kind: 'failure', hash: '#replay/failure', label: 'Matched repair decisions'},
      {kind: 'grade', hash: '#replay/grade', label: 'Source and behavioral checks'},
      {kind: 'pair', hash: '#replay/pair', label: 'Both systems on this layout'});
    return events;
  }

  function scoreTable(container, key, domain) {
    const section = node('section'), panel = node('div', null, 'study-table'), table = node('table');
    const head = table.createTHead().insertRow();
    for (const label of ['Pairs repaired', ...Object.values(arms)]) {
      const th = node('th', label);
      th.scope = 'col'; head.append(th);
    }
    for (const agent of scoreRows(domain)) {
      const body = table.createTBody();
      for (const [label, ...values] of agent.rows) {
        const row = body.insertRow(), th = node('th', label);
        th.scope = 'row';
        row.append(th, ...values.map(value => node('td', value)));
      }
    }
    table.createCaption().textContent = families[key] + ' repair results';
    table.caption.className = 'sr-only';
    panel.tabIndex = 0;
    panel.setAttribute('role', 'region');
    panel.setAttribute('aria-label', table.caption.textContent);
    panel.append(table);
    section.append(node('h3', families[key]), panel);
    container.append(section);
  }

  function verdict(ep) {
    if (ep.success) return 'Repaired';
    return ep.submitted ? 'Patch failed' : 'No patch submitted';
  }

  function decisions(frame, replay) {
    const grid = node('div', null, 'decision-grid');
    for (const [arm, label] of Object.entries(arms)) {
      const ep = replay.episodes[arm], panel = node('section', null, ep.success ? '' : 'failed');
      panel.append(node('h4', label), node('p', verdict(ep), 'verdict'));
      if (ep.submitted) {
        panel.append(node('p', 'Submitted a ' + ep.scope + ' ' + ep.edit + ' edit.'));
      } else if (ep.scope) {
        panel.append(node('p', 'Chose a ' + ep.scope + ' fix.'));
      }
      if (ep.reason) panel.append(node('p', ep.reason));
      panel.append(node('p', ratio(ep.grade.checks - ep.grade.failures, ep.grade.checks) + ' behavioral checks passed.'));
      grid.append(panel);
    }
    frame.append(grid);
  }

  function showGrades(frame, episodes) {
    for (const [arm, label] of Object.entries(arms)) {
      const ep = episodes[arm], grade = ep.grade, last = ep.trace.at(-1);
      frame.append(node('h4', label + ' · ' + verdict(ep)));
      fields(frame, [['Behavioral checks passed', ratio(grade.checks - grade.failures, grade.checks)],
        ['Consumer regressions', num(grade.sibling_regressions)], ['Submitted edit', ep.edit]]);
      source(frame, 'Original source', grade.source_before);
      if (ep.submitted) source(frame, 'Source after submission', grade.source_after);
      raw(frame, ep.evaluator_stop ? 'Evaluator stop and grade' : 'Recorded submission and grade', ep.evaluator_stop || last);
    }
  }

  function render(frame, event, replay) {
    const search = replay.localization;
    if (event.kind === 'batch') {
      frame.append(node('p', search.clue.label));
      fields(frame, [['Exports', num(search.initial.data.exports.length)], ['Observed failures', search.initial.data.failures]]);
      raw(frame, 'Batch manifest', search.initial);
    } else if (event.kind === 'check') {
      renderCheck(frame, event.step);
    } else if (event.kind === 'selection') {
      frame.append(node('p', 'The frozen locator selected ' + search.export + ' after ' + amount(search.checks.length, 'group check') + '.'));
      fixture(frame, search.selected.observation.data);
      raw(frame, 'Selection and handoff', search.selected);
    } else if (event.kind === 'inspect') {
      const {baseline, updated} = event.steps;
      if (baseline && updated && JSON.stringify(baseline) === JSON.stringify(updated)) {
        frame.append(node('p', 'Both checkpoints followed this record.'));
        inspection(frame, baseline);
      } else {
        for (const [arm, step] of Object.entries(event.steps)) {
          frame.append(node('h4', arms[arm]));
          if (step) inspection(frame, step);
          else frame.append(node('p', 'This checkpoint had completed its investigation.'));
        }
      }
    } else if (event.kind === 'failure') {
      decisions(frame, replay);
      fixture(frame, replay.episodes[replay.arm].initial.data);
    } else if (event.kind === 'grade') {
      showGrades(frame, replay.episodes);
    } else if (event.kind === 'pair') {
      for (const [agent, label] of Object.entries(agents)) {
        frame.append(node('h4', label));
        const rows = replay.pair.agents[agent].flatMap(member => Object.entries(arms).map(([arm, title]) =>
          ['System ' + member.member.toUpperCase() + ' · ' + title, verdict(member[arm])]));
        fields(frame, rows);
      }
      raw(frame, 'Per-case decisions and grades', replay.pair);
    }
  }

  if (commonJS) module.exports = {scoreRows, eventsFor};
  if (typeof document === 'undefined' || !root.PATCHWORK_EDIT) return;
  const {config, scores, replay, training} = root.PATCHWORK_EDIT;
  for (const key of Object.keys(families)) scoreTable(id('score-tables'), key, scores.domains[key]);
  id('manifest').textContent = amount(scores.domains.telemetry.layouts, 'fresh telemetry pair') + ' and ' +
    amount(scores.domains.retention.layouts, 'fresh retention pair') + '. A pair passes when both members meet their contracts.';
  const retained = scores.domains.retention.agents;
  id('preservation').textContent = Object.entries(agents).map(([k, label]) => label + ' preserved ' +
    ratio(retained[k].matched_trajectories, retained[k].baseline.episodes) + ' retention action sequences and ' +
    ratio(retained[k].matched_grades, retained[k].baseline.episodes) + ' grades').join('. ') + '.';
  id('training').textContent = 'Each agent learned the telemetry edit from ' + amount(training.frozen.episodes, 'training episode') +
    ' on seeds ' + config.training_seed_range.join('–') + '. The locator, investigation, scope and retention edit decisions stayed frozen.';
  id('locator').textContent = Object.entries(families).map(([key, family]) => family + ' seeds ' + config[key + '_seed_range'].join('–') +
    ' used ' + amount(scores.domains[key].locator.checks, 'group check') + ' across ' + amount(scores.domains[key].locator.located, 'located export')).join('. ') + '.';
  if (location.hostname === 'arhaan2.github.io') document.querySelector('[data-record]').href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/edit-v1.json';
  id('scores').hidden = false;
  id('fallback').hidden = true;
  if (!replay) {
    id('reason').textContent = 'All baseline and edit-trained episodes passed. The evaluation recorded no failed episode.';
    return;
  }
  id('replay-title').textContent = 'First failure · ' + arms[replay.arm];
  id('reason').textContent = families[replay.domain] + ' layout ' + replay.seed + ' · ' + agents[replay.agent] + ' agent · system ' +
    replay.member.toUpperCase() + '. ' + (scores.first_updated_failure ? 'The first edit-trained failure occurred on ' +
    families[scores.first_updated_failure.domain].toLowerCase() + ' layout ' + scores.first_updated_failure.seed + '.' :
    'Every edit-trained episode passed in both codebases.');
  reader.startReplay(eventsFor(replay), '#replay/failure', 'first failure', (frame, event) => render(frame, event, replay));
})(typeof window === 'undefined' ? globalThis : window);
