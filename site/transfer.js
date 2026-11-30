/* Read a frozen-agent transfer episode and the separate reference run. */
(function (root) {
  'use strict';
  const reader = typeof module === 'object' && module.exports ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const {agents, amount, id, node, num, ratio} = reader;
  const records = typeof module === 'object' && module.exports ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {raw, fields, fixture, source, renderCheck, inspection} = records;
  const display = key => String(key).replaceAll('_', ' ');

  function scoreRows(scores) {
    const results = Object.keys(agents).map(agent => scores.agents[agent]);
    return [
      ['Pairs repaired', ...results.map(s => ratio(s.pairs, scores.layouts))],
      ['Systems repaired', ...results.map(s => ratio(s.verified, s.episodes))],
      ['Source edits submitted', ...results.map(s => num(s.submitted))],
      ['Complete evidence paths', ...results.map(s => ratio(s.route_complete, s.episodes))],
      ['Correct patch scopes', ...results.map(s => ratio(s.scope_correct, s.episodes))],
      ['Consumer regressions', ...results.map(s => num(s.consumer_regressions))]
    ];
  }

  function eventsFor(replay) {
    if (!replay) return [];
    const events = [{hash: '#replay/batch', label: 'Batch report', kind: 'batch'}];
    replay.localization.checks.forEach((step, i) => events.push({
      hash: '#replay/check/' + (i + 1), label: 'Group check ' + (i + 1), kind: 'check', step
    }));
    events.push({hash: '#replay/selection', label: 'Export selection', kind: 'selection'});
    replay.episode.trace.forEach((step, i) => events.push({
      hash: '#replay/agent/' + (i + 1), label: 'Agent · ' + (step.action.type === 'inspect' ? 'Inspect ' : 'Submit ') + step.action.component,
      kind: 'agent', step
    }));
    events.push({hash: '#replay/failure', label: 'Where the agent stopped', kind: 'failure'},
      {hash: '#replay/control', label: 'Reference repair', kind: 'control'},
      {hash: '#replay/pair', label: 'Both agents on this pair', kind: 'pair'});
    return events;
  }

  function render(frame, event, replay) {
    const {episode, localization: search, control} = replay;
    const report = episode.initial?.data || search.selected.observation.data;
    if (event.kind === 'batch') {
      frame.append(node('p', search.clue.label));
      fields(frame, [['Exports', num(search.initial.data.exports.length)], ['Observed failures', search.initial.data.failures]]);
      fixture(frame, search.initial.data);
      raw(frame, 'Batch report and manifest', search.initial);
    } else if (event.kind === 'check') {
      renderCheck(frame, event.step);
    } else if (event.kind === 'selection') {
      frame.append(node('p', 'The one-clue locator selected ' + search.export + ' after ' + amount(search.checks.length, 'group check') + '.'));
      fixture(frame, search.selected.observation.data);
      raw(frame, 'Recorded selection and handoff', search.selected);
    } else if (event.kind === 'agent') {
      inspection(frame, event.step);
    } else if (event.kind === 'failure') {
      frame.append(node('p', episode.reason, 'failure-note'));
      if (episode.policy_key?.startsWith('edit:')) {
        frame.append(node('p', 'The agent chose a ' + episode.scope + ' fix. The evaluator closed the episode with the original converter still installed.'));
      }
      fixture(frame, report);
      fields(frame, [['Failure stage', display(episode.failure_stage)], ['Unsupported decision', episode.policy_key],
        ['Evidence records followed', num(episode.route.length)], ['Source edit submitted', episode.submitted ? 'Yes' : 'No'],
        ['Failing behavioral checks', ratio(episode.grade.failures, episode.grade.checks)]]);
      if (episode.evaluator_stop) raw(frame, 'Recorded evaluator stop', episode.evaluator_stop);
      if (episode.submitted) raw(frame, 'Submitted patch and grade', episode.trace.at(-1));
    } else if (event.kind === 'control') {
      frame.append(node('p', 'The reference run located the same export by ordinary halving, then repaired system ' + replay.member.toUpperCase() + '.'));
      const {grade} = control;
      fields(frame, [['Verdict', control.success ? 'Repaired' : 'Failed'], ['Scope', control.scope], ['Edit', control.edit],
        ['Behavioral checks passed', grade?.checks != null ? ratio(grade.checks - grade.failures, grade.checks) : null]]);
      source(frame, 'Installed source', grade?.source_before);
      source(frame, 'Reference patch', grade?.source_after);
      raw(frame, 'Reference repair transcript after export selection', control.trace);
    } else if (event.kind === 'pair') {
      frame.append(node('p', 'All four frozen runs used the same selected export on this layout.'));
      for (const [agent, label] of Object.entries(agents)) {
        frame.append(node('h4', label));
        fields(frame, replay.pair.agents[agent].map(s => ['System ' + s.member.toUpperCase(), s.success ? 'Repaired' :
          'Stopped at ' + display(s.failure_stage) + ' · ' + s.scope + ' scope · ' + (s.submitted ? 'patch submitted' : 'no patch submitted')]));
      }
      raw(frame, 'Outcomes for this layout', replay.pair);
    }
  }

  if (typeof module === 'object' && module.exports) module.exports = {scoreRows, eventsFor};
  if (typeof document === 'undefined') return;
  const data = root.PATCHWORK_TRANSFER;
  if (!data) return;
  const {scores, config, replay} = data;
  id('manifest').textContent = amount(scores.layouts, 'fresh pair') + ' · seeds ' + config.test_seed_range.join('–') + '. Each pair contains two consumer contracts.';
  for (const [name, ...cells] of scoreRows(scores)) {
    const tr = node('tr'), head = node('th', name);
    head.scope = 'row';
    tr.append(head, ...cells.map(value => node('td', value)));
    id('measures').append(tr);
  }
  id('search').textContent = 'The frozen locator identified ' + num(scores.locator.located) + ' of ' + num(scores.layouts) +
    ' failing exports. It used ' + amount(scores.locator.checks, 'group check') + ' in total. Across all ' +
    num(scores.locator.exports_verified) + ' possible target positions, each export could be isolated within ' + amount(scores.locator.max_possible_checks, 'check') + '.';
  id('control-summary').textContent = 'The reference investigator repaired ' + num(scores.control.verified) + ' of ' + amount(scores.control.episodes, 'system') +
    ', passing both members on ' + num(scores.control.pairs) + ' of ' + amount(scores.layouts, 'pair') + '.';
  if (location.hostname === 'arhaan2.github.io') document.querySelector('[data-record]').href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/transfer-v1.json';
  id('scores').hidden = false;
  id('fallback').hidden = true;
  if (!replay) {
    id('reason').textContent = 'Both frozen agents repaired every held-out system. The run recorded no failed episode.';
    return;
  }
  id('replay-title').textContent = 'First failed repair';
  id('reason').textContent = 'Layout ' + replay.seed + ' · ' + agents[replay.agent] + ' agent · system ' + replay.member.toUpperCase() + ' · ' + replay.localization.export;
  reader.startReplay(eventsFor(replay), '#replay/failure', 'first failure', (frame, event) => render(frame, event, replay));
})(typeof window === 'undefined' ? globalThis : window);
