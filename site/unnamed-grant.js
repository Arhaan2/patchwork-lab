/* The reader presents the public observations and grades of one recorded repository. */
(function (root) {
  'use strict';
  const agents = {frozen: 'Level-eight agent', fresh: 'Scale-trained agent'};
  const checks = {
    owner: 'Owner records retained', current_partner: 'Current partner records retained',
    revoked_partner: 'Revoked partner records excluded', unrelated: 'Unrelated records excluded',
    target_exact: 'Target batches with exact output', healthy_endpoints: 'Healthy endpoints preserved'
  };
  const stages = {localization: 'endpoint search', trace: 'source investigation', repair: 'code repair'};
  const fmt = new Intl.NumberFormat('en-US', {maximumFractionDigits: 2});
  const count = n => fmt.format(n);
  const ratio = (a, b) => count(a) + ' / ' + count(b);
  const label = word => word.charAt(0).toUpperCase() + word.slice(1).replaceAll('_', ' ');
  const link = (agent, arm, event) => '#replay/' + agent + '/' + arm + '/' + event;

  function eventsFor(ep) {
    const events = [{id: 'report', label: 'Opening bug report'}];
    if (ep.manifest_reads) events.push({id: 'manifest', label: 'Read the export manifest'});
    for (const group of ep.group_steps) {
      events.push({id: 'group-' + group.number, label: 'Group check ' + group.number, group});
    }
    events.push({id: 'selection', label: 'Endpoint selection'});
    ep.steps.forEach((step, i) => {
      events.push({id: 'action-' + (i + 1), label: label(step.action) + (step.path ? ' · ' + step.path.split('/').pop() : ''), step});
    });
    if (ep.actions || ep.patch) events.push({id: 'patch', label: 'Submitted patch'});
    events.push({id: 'checks', label: 'Behavioral checks'});
    return events;
  }

  function current(replay, hash) {
    const [, candidate, condition, requested] = hash.split('/');
    const valid = hash.startsWith('#replay/') && Object.hasOwn(replay.episodes, candidate)
      && Object.hasOwn(replay.episodes[candidate], condition);
    const agent = valid ? candidate : replay.agent, arm = valid ? condition : replay.arm;
    const ep = replay.episodes[agent][arm], events = eventsFor(ep);
    let initial = 'report';
    if (!ep.success) {
      initial = ep.failure_stage === 'localization' ? 'selection' : 'checks';
    } else if (replay.reason === 'first_group_difference' && replay.group_number) {
      initial = 'group-' + replay.group_number;
    }
    const index = events.findIndex(e => e.id === (valid && requested ? requested : initial));
    return {agent, arm, ep, events, index: Math.max(index, 0)};
  }

  function scoreRows(score, pairs) {
    return [
      ['Pairs fully repaired', s => ratio(s.pairs, pairs)],
      ['Correct endpoint', s => ratio(s.located, pairs * 2)],
      ['Correct fault layer', s => ratio(s.correct_layer, pairs * 2)],
      ['Successful repairs', s => ratio(s.episodes, pairs * 2)],
      ['Mean group checks', s => count(s.mean_group_checks)],
      ['Most group checks', s => count(s.max_group_checks)],
      ['Exports run in group checks', s => count(s.endpoint_executions)],
      ['Mean repair actions', s => count(s.mean_actions)],
      ['Healthy endpoint regressions', s => count(s.regressions)]
    ].map(([name, fn]) => [name, fn(score.unnamed), fn(score.named)]);
  }

  if (typeof module === 'object' && module.exports) module.exports = {eventsFor, current, scoreRows, link};
  const study = root.GRANT_SEARCH_VIEW;
  const data = study ? study.data : root.UNNAMED_GRANT_STUDY;
  if (!root.document || !data) return;
  const {summary, replay} = data;
  const byId = id => document.getElementById(id);
  function el(tag, content) {
    const node = document.createElement(tag);
    if (content != null) node.textContent = content;
    return node;
  }
  function table(caption, columns, rows) {
    const grid = el('table');
    grid.createCaption().textContent = caption;
    function heading(text, scope) {
      const cell = el('th', text);
      cell.scope = scope;
      return cell;
    }
    const head = grid.createTHead().insertRow();
    head.append(...columns.map(name => heading(name, 'col')));
    const body = grid.createTBody();
    for (const [name, ...values] of rows) body.insertRow().append(heading(name, 'row'), ...values.map(v => el('td', v)));
    return grid;
  }
  if (study) {
    study.renderScores({el, table, agents, count, ratio});
  } else for (const [agent, name] of Object.entries(agents)) {
    const score = summary.agents[agent], box = el('div');
    box.className = 'score';
    box.append(table(name, ['Measure', 'Unnamed', 'Named'], scoreRows(score, summary.pairs)));
    const p = score.paired;
    box.append(el('p', 'Across matched pairs, ' + p.both + ' passed in both conditions, ' + p.unnamed_only +
      ' only in the unnamed run, ' + p.named_only + ' only in the named run, and ' + p.neither + ' in neither.'));
    byId('score-tables').append(box);
  }
  byId('cohort').textContent += ' The evaluation used ' + count(summary.pairs) + ' fresh pairs and allowed ' +
    count(summary.group_budget) + ' group checks and ' + count(summary.repair_budget) + ' repair actions per unnamed episode.';
  const chosen = replay.episodes[replay.agent][replay.arm];
  let selection = 'All held-out repairs passed. This is the first successful unnamed run';
  if (replay.reason === 'first_failure') selection = 'First failure during ' + stages[chosen.failure_stage];
  if (replay.reason === 'first_group_difference') selection = 'All held-out repairs passed. This recording shows the first group that differs between the manifest rule and learned search';
  byId('selection').textContent = selection + '. Layout ' + replay.seed + ', member ' + replay.member.toUpperCase() + '.';
  byId('reader').hidden = false;
  byId('fallback').hidden = true;

  function code(frame, text) {
    const pre = el('pre');
    pre.append(el('code', text));
    frame.append(pre);
  }
  function patch(frame, diff) {
    if (!diff) {
      frame.append(el('p', 'The agent submitted no source change.'));
      return;
    }
    const pre = el('pre'), body = el('code');
    pre.className = 'diff';
    for (const line of diff.trimEnd().split('\n')) {
      const row = el('span', line || ' ');
      if (line.startsWith('+') && !line.startsWith('+++')) row.className = 'added';
      if (line.startsWith('-') && !line.startsWith('---')) row.className = 'removed';
      body.append(row);
    }
    pre.append(body);
    frame.append(pre);
  }
  function groupResult(frame, g) {
    const metric = el('p', count(g.before) + ' → ' + count(g.after) + ' candidate' + (g.after === 1 ? '' : 's'));
    metric.className = 'group-count';
    const split = el('div');
    split.className = 'group-split';
    split.setAttribute('aria-hidden', 'true');
    for (const [size, keep] of [[g.checked, g.mismatch], [g.before - g.checked, !g.mismatch]]) {
      const part = el('span');
      part.style.flexGrow = String(size);
      if (keep) part.className = 'kept';
      split.append(part);
    }
    const decision = g.mismatch ? 'The check found a mismatch. The agent kept the tested group.'
      : 'All tested exports matched. The agent kept the remaining group.';
    frame.append(metric, split, el('p', 'Tested ' + count(g.checked) + ' of ' + count(g.before) + ' candidate exports. ' + decision));
    if (g.members?.length) {
      const details = el('details');
      details.className = 'audited-routes';
      details.append(el('summary', 'Show the ' + count(g.members.length) + ' tested endpoint IDs'));
      details.addEventListener('toggle', () => {
        if (details.open && !details.querySelector('pre')) code(details, g.members.join('\n'));
      });
      frame.append(details);
      return;
    }
    const range = el('p', g.membership ? 'First and last tested endpoints in the ' + g.membership + ' list' : 'Endpoints tested in sorted order');
    range.className = 'range';
    frame.append(range);
    code(frame, g.first === g.last ? g.first : g.first + ' … ' + g.last);
  }
  function render(s) {
    const ev = s.events[s.index], ep = s.ep, frame = byId('frame');
    const h = el('h3', ev.step ? label(ev.step.action) : ev.label);
    h.id = 'event-heading';
    frame.replaceChildren(h);
    if (ev.id === 'report') {
      frame.append(el('p', ep.report));
    } else if (ev.id === 'manifest') {
      frame.append(el('p', 'The public manifest lists ' + count(ep.manifest_eligible) + ' partner-enabled exports among ' +
        count(summary.endpoints) + ' endpoints. These exports form the search pool.'));
    } else if (ev.group) {
      groupResult(frame, ev.group);
      if (study && (s.arm === 'learned' || s.arm === 'manifest')) {
        const other = s.arm === 'learned' ? 'manifest' : 'learned';
        const peer = replay.episodes[s.agent][other]?.group_steps.find(g => g.number === ev.group.number);
        if (peer) {
          const comparison = el('a', 'Compare with ' + study.labels[other].toLowerCase() + ' at check ' + peer.number + ' (' + count(peer.checked) + ' tested)');
          comparison.href = link(s.agent, other, 'group-' + peer.number);
          comparison.className = 'compare-check';
          frame.append(comparison);
        }
      }
    } else if (ev.id === 'selection') {
      frame.append(el('p', s.arm === 'named' ? 'The control received the endpoint in the bug report.'
        : 'The agent selected an endpoint after ' + count(ep.group_checks) + ' group checks.'));
      if (ep.selected_route) code(frame, ep.selected_route);
      frame.append(el('p', ep.located ? 'The selected endpoint matched the failing export.' : 'The agent failed to locate the affected export.'));
    } else if (ev.id === 'patch') {
      patch(frame, ep.patch);
    } else if (ev.id === 'checks') {
      const detail = ep.success ? 'The repair passed.' : 'The episode failed during ' + stages[ep.failure_stage] + '.';
      frame.append(el('p', detail + ' The recorded defect was in the ' + replay.fault_kind + '.'));
      if (ep.grade?.checks) {
        frame.append(table('Checks on recorded outputs', ['Behavior', 'Passed / tested'],
          Object.entries(ep.grade.checks).map(([name, result]) => [checks[name] || label(name), ratio(result.passed, result.total)])));
      }
    } else {
      if (ev.step.path && !ev.step.detail.includes(ev.step.path)) frame.append(el('p', ev.step.path));
      code(frame, ev.step.detail);
    }
    byId('agent').value = s.agent;
    byId('arm').value = s.arm;
    byId('event').replaceChildren(...s.events.map(e => new Option(e.label, e.id)));
    byId('event').value = ev.id;
    byId('position').textContent = 'Event ' + (s.index + 1) + ' of ' + s.events.length;
    byId('previous').disabled = s.index === 0;
    byId('next').disabled = s.index === s.events.length - 1;
    byId('permalink').href = link(s.agent, s.arm, ev.id);
    byId('run-outcome').textContent = count(ep.group_checks) + ' group checks · ' +
      (study ? count(ep.endpoint_executions) + ' endpoint calls · ' : '') + count(ep.actions) + ' repair actions';
  }
  let state;
  function load() { state = current(replay, location.hash); render(state); }
  function go(agent, arm, event) {
    history.replaceState(history.state, '', link(agent, arm, event));
    load();
  }
  function switchRun() {
    const agent = byId('agent').value, arm = byId('arm').value;
    const options = eventsFor(replay.episodes[agent][arm]), want = state.events[state.index];
    const next = options.find(e => e.id === want.id);
    go(agent, arm, next ? next.id : 'selection');
  }
  byId('agent').addEventListener('change', switchRun);
  byId('arm').addEventListener('change', switchRun);
  byId('event').addEventListener('change', () => go(state.agent, state.arm, byId('event').value));
  for (const [id, offset] of [['previous', -1], ['next', 1]]) {
    byId(id).addEventListener('click', () => go(state.agent, state.arm, state.events[state.index + offset].id));
  }
  function scrollReplay() { if (location.hash.startsWith('#replay/')) byId('replay').scrollIntoView(); }
  window.addEventListener('hashchange', () => { if (location.hash.startsWith('#replay')) { load(); scrollReplay(); } });
  load();
  scrollReplay();
})(typeof window === 'undefined' ? globalThis : window);
