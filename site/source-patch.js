/* Render native benchmark observations and the source the agent submitted. */
(function (root) {
  'use strict';
  const common = typeof module === 'object' && module.exports;
  const reader = common ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = common ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, ratio, num, id, node} = reader;
  const arms = {numeric: 'Numeric edit', source: 'Source patch'};

  function eventsFor(replay) {
    if (!replay) return [];
    const events = [{hash: '#replay/batch', label: 'Batch report', kind: 'batch'}];
    replay.localization.forEach((step, index) => {
      const select = step.action.type === 'select_export';
      events.push({hash: select ? '#replay/selection' : '#replay/check/' + (index + 1),
        label: select ? 'Select the export' : 'Group check ' + (index + 1), kind: 'locate', step});
    });
    if (replay.phase === 'localization') return events;
    const member = replay.member ?? 'a';
    const focus = replay.members?.[member];
    if (!focus) return events;
    const active = focus[replay.arm] || focus.source;
    active.steps.filter(s => s.action.type === 'inspect').forEach((step, i) => {
      const data = step.observation.data;
      events.push({hash: '#replay/inspect/' + (i + 1), label: 'Inspect ' + (data.kind || 'record').replaceAll('_',' '),
        kind: 'inspect', step});
    });
    events.push({hash: '#replay/patch', label: 'System ' + member.toUpperCase() + ' · compare patches', kind: 'patch', member});
    const other = member === 'a' ? 'b' : 'a';
    if (replay.members[other]) events.push({hash: '#replay/paired-patch', label: 'System ' + other.toUpperCase() + ' · compare patches', kind: 'patch', member: other});
    events.push({hash: '#replay/grades', label: 'Grader verdicts', kind: 'grades'});
    return events;
  }

  function patchCode(panel, diff, source) {
    if (!diff && !source) return;
    const pre = node('pre', null, 'patch-code'), code = node('code');
    const lines = (diff || source).trimEnd().split('\n');
    for (const line of lines) {
      if (diff && (line.startsWith('--- ') || line.startsWith('+++ ') || line.startsWith('@@'))) continue;
      const style = !diff ? '' : line.startsWith('+') ? 'diff-add' : line.startsWith('-') ? 'diff-remove' : '';
      code.append(node('span', line, style));
    }
    pre.append(code); panel.append(pre);
  }

  function terminalAction(ep) {
    return ep.steps.findLast(s => s.action.type === 'submit')?.action;
  }

  function gradeText(ep) {
    const g = ep.grade || {};
    const verdict = ep.passed ? 'Verified' : 'Failed';
    if (!Number.isInteger(g.checks)) return verdict + ' · ' + (g.message || 'No behavioral grade recorded');
    return verdict + ' · ' + ratio(g.checks - g.failures, g.checks) + ' checks passed · ' +
      amount(g.sibling_regressions, 'consumer regression');
  }

  function patch(frame, pair) {
    const action = terminalAction(pair.source);
    const observed = pair.source.steps.find(s => s.observation.data.kind === 'unit_contract');
    if (observed) {
      const contract = observed.observation.data.contract;
      frame.append(node('p', 'The inspected contract defines one output block as ' + amount(contract.fine_per_coarse, 'byte') + '.'));
    }
    const grid = node('div', null, 'patch-columns');
    for (const [arm, title] of Object.entries(arms)) {
      const ep = pair[arm], submission = terminalAction(ep), panel = node('section');
      panel.append(node('h4', title));
      if (submission) {
        panel.append(node('p', arm === 'numeric' ? 'Set the factor to ' + num(submission.factor) + '.' :
          'The agent submitted this replacement source.'));
        patchCode(panel, ep.diff, ep.source_after);
      }
      panel.append(node('p', gradeText(ep), 'grade-line'));
      if (ep.grade?.source_error) panel.append(node('p', ep.grade.source_error));
      grid.append(panel);
    }
    frame.append(grid);
    if (action) records.fields(frame, [['Destination', action.component], ['Governing citation', action.citation]]);
    if (action?.source) records.raw(frame, 'Complete source submission', action);
    const boundary = pair.source.grade?.boundary;
    if (boundary) frame.append(node('p', 'At ' + amount(boundary.reading, 'byte') + ' the grader expected ' + boundary.expected +
      (boundary.actual == null ? ' and the converter failed to return an integer.' : ' and the submitted source returned ' + boundary.actual + '.')));
  }

  function render(frame, event, replay) {
    if (event.kind === 'batch') {
      const data = replay.initial.data;
      frame.append(node('p', 'The batch contains ' + amount(data.exports.length, 'export') + '.'));
      if (data.clue) frame.append(node('p', data.clue.label));
      records.raw(frame, 'Batch observation', replay.initial);
    } else if (event.kind === 'locate') {
      const s = event.step, d = s.observation.data;
      if (s.action.type === 'select_export') {
        frame.append(node('p', 'Selected export · ' + s.action.component));
        records.fixture(frame, d);
      } else if ('failed' in d) {
        frame.append(node('p', d.failed ? 'The tested group reproduced the failure.' : 'The tested group passed.'));
        records.fields(frame, [['Candidates retained', d.candidates?.length], ['Group checks used', s.info.group_checks]]);
      }
      if (d.message) frame.append(node('p', d.message));
      records.raw(frame, 'Recorded group action and result', s);
    } else if (event.kind === 'inspect') {
      records.inspection(frame, event.step);
    } else if (event.kind === 'patch') {
      patch(frame, replay.members[event.member]);
    } else {
      for (const [m, pair] of Object.entries(replay.members)) {
        for (const [arm,title] of Object.entries(arms)) {
          const ep = pair[arm];
          frame.append(node('h4', 'System ' + m.toUpperCase() + ' · ' + title), node('p', gradeText(ep)));
          if (ep.grade?.source_error) frame.append(node('p', ep.grade.source_error));
          records.raw(frame, 'Actions and behavioral grade', ep.steps);
        }
      }
    }
  }

  if (common) module.exports = {eventsFor, terminalAction, gradeText};
  if (typeof document === 'undefined' || !root.PATCHWORK_SOURCE_PATCH) return;
  const {config, scores, replay} = root.PATCHWORK_SOURCE_PATCH;
  for (const [agent,label] of Object.entries(agents)) {
    for (const [arm,title] of Object.entries(arms)) {
      const value = scores.agents[agent][arm], row = node('tr'), name = node('th', label);
      name.scope = 'row';
      row.append(name, node('td',title), node('td',ratio(value.pairs, scores.layouts)),
        node('td',ratio(value.cited, value.episodes)), node('td',num(value.consumer_regressions)));
      id('rows').append(row);
    }
  }
  id('cohort').textContent = amount(scores.layouts, 'fresh layout pair') + '. Both members must pass the same grader for the pair to count.';
  id('training').textContent = 'Each source writer tried 16 arithmetic expressions on a separate set of ' +
    amount(root.PATCHWORK_SOURCE_PATCH.training.frozen.layouts, 'training pair') +
    '. The grader rewarded each submitted program. Both numeric agents kept their released checkpoints.';
  id('grading').textContent = 'All four runs used the same one-clue locator and the same inspected contract in each case. Each agent had ' +
    num(config.group_budget) + ' group checks and ' + num(config.repair_budget) + ' repair actions. The grader checked the converter, its inheriting consumer and a consumer with an override.';
  id('scores').hidden = false; id('fallback').hidden = true;
  if (location.protocol === 'file:') id('results-file').href = '../benchmarks/source-patch-v1.json';
  if (!replay) return;
  const failed = replay.selection === 'first_failure';
  id('replay-title').textContent = failed ? 'First failed episode' : 'First successful example';
  id('reason').textContent = [failed ? replay.reason : 'Every held-out repair passed.', 'Layout ' + replay.seed,
    agents[replay.agent], replay.phase === 'localization' ? 'locator' : 'system ' + replay.member.toUpperCase(),
    failed ? arms[replay.arm] : null].filter(Boolean).join(' · ');
  const events = eventsFor(replay);
  const focus = events.some(e => e.hash === '#replay/patch') ? '#replay/patch' : events.at(-1).hash;
  reader.startReplay(events, focus, failed ? 'first failure' : 'successful example', (frame,event) => render(frame,event,replay));
})(typeof window === 'undefined' ? globalThis : window);
