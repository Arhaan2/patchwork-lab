/* The replay reads observations captured by the Python evaluation. */
(function (root) {
  'use strict';

  const agents = { frozen: 'Level-eight agent', fresh: 'Scale-trained agent' };
  const arms = { blind: 'Bug report only', hinted: 'Bug report and file hint' };
  const checkNames = {
    owner: 'Owner records retained', current_partner: 'Approved partner records retained',
    revoked_partner: 'Revoked partner records excluded', unrelated: 'Unrelated records excluded',
    target_exact: 'Target batches matching expected output', healthy_endpoints: 'Healthy endpoints preserved'
  };
  const num = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });
  const count = value => num.format(value);
  const display = value => typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  const title = text => {
    const phrase = String(text).replaceAll('_', ' ');
    return phrase.charAt(0).toUpperCase() + phrase.slice(1);
  };

  function eventsFor(episode) {
    const steps = episode.steps.map((step, i) => {
      const name = step.path ? ' · ' + step.path.split('/').at(-1) : '';
      return {id: 'action-' + (i + 1), label: (i + 1) + '. ' + title(step.action) + name, step};
    });
    return [
      { id: 'report', label: 'Opening bug report' }, ...steps,
      { id: 'patch', label: 'Submitted code change' },
      { id: 'checks', label: 'Behavioral checks' }
    ];
  }

  function current(replay, hash) {
    const [, agent, arm, id] = hash.split('/');
    const run = hash.startsWith('#replay/') && Object.hasOwn(agents, agent) && Object.hasOwn(arms, arm)
      && replay.episodes[agent]?.[arm];
    const episode = run || replay.episodes[replay.agent][replay.arm];
    const events = eventsFor(episode);
    // A direct replay link opens on the first failure's actual grader output.
    const initial = replay.reason === 'first_failure' ? 'checks' : 'report';
    const index = events.findIndex(event => event.id === (run && id ? id : initial));
    return {
      agent: run ? agent : replay.agent, arm: run ? arm : replay.arm,
      episode, events, index: Math.max(0, index)
    };
  }

  function link(agent, arm, id) { return '#replay/' + agent + '/' + arm + '/' + id; }

  function scoreRows(scores, pairs) {
    const ratio = (n, d) => count(n) + ' / ' + count(d);
    return [
      ['Complete pairs', arm => ratio(arm.pairs, pairs)],
      ['Individual repairs', arm => ratio(arm.episodes, pairs * 2)],
      ['Loader repairs', arm => ratio(arm.by_fault.loader, pairs)],
      ['Exporter repairs', arm => ratio(arm.by_fault.exporter, pairs)],
      ['Mean source reads per episode', arm => count(arm.mean_reads)],
      ['Mean actions per episode', arm => count(arm.mean_actions)],
      ['Healthy endpoint regressions', arm => count(arm.regressions)]
    ].map(([measure, format]) => [measure, format(scores.blind), format(scores.hinted)]);
  }

  if (typeof module === 'object' && module.exports) {
    module.exports = { current, eventsFor, link, scoreRows };
  }
  if (!root.document || !root.GRANT_SOURCE_STUDY) return;
  const { summary, replay } = root.GRANT_SOURCE_STUDY;
  const byId = id => document.getElementById(id);
  const el = (tag, text) => {
    const element = document.createElement(tag);
    if (text != null) element.textContent = String(text);
    return element;
  };
  const th = (text, scope) => {
    const element = el('th', text);
    element.scope = scope;
    return element;
  };
  function table(caption, columns, rows) {
    const element = el('table');
    element.createCaption().textContent = caption;
    const head = element.createTHead().insertRow();
    for (const column of columns) head.append(th(column, 'col'));
    const body = element.createTBody();
    for (const [name, ...cells] of rows) {
      const row = body.insertRow();
      row.append(th(name, 'row'), ...cells.map(cell => el('td', cell)));
    }
    return element;
  }

  for (const [key, name] of Object.entries(agents)) {
    const card = el('div');
    card.className = 'score';
    const scores = summary.agents[key];
    card.append(table(name, ['Measure', 'No hint', 'File hint'], scoreRows(scores, summary.pairs)));
    const p = scores.paired;
    card.append(el('p', 'Of the ' + count(summary.pairs) + ' pairs, repairs passed in both conditions for ' +
      count(p.both) + ', only with the hint for ' + count(p.hint_only) + ', only without it for ' +
      count(p.blind_only) + ', and in neither condition for ' + count(p.neither) + '.'));
    byId('score-tables').append(card);
  }
  byId('cohort').textContent = count(summary.train_pairs) + ' training pairs and ' + count(summary.pairs) +
    ' held-out pairs. Both agents received the same test cases and a budget of ' + count(summary.budget) +
    ' actions per episode.';
  byId('fallback').hidden = true;
  const selection = replay.reason === 'first_failure' ? 'First recorded failure' : 'All evaluated repairs passed. First successful example';
  byId('selection').textContent = selection + ' · Layout ' + replay.seed + ', member ' + title(replay.member) +
    ' · ' + agents[replay.agent] + ' · ' + arms[replay.arm] + '. Compare the four runs on this repository.';
  byId('reader').hidden = false;

  function renderPatch(frame, source) {
    if (!source) {
      frame.append(el('p', 'The agent submitted no code change.'));
      return;
    }
    const pre = el('pre'), code = el('code');
    pre.className = 'diff';
    for (const line of source.split('\n')) {
      const row = el('span', line || ' ');
      if (line.startsWith('+') && !line.startsWith('+++')) row.className = 'added';
      if (line.startsWith('-') && !line.startsWith('---')) row.className = 'removed';
      code.append(row);
    }
    pre.append(code);
    frame.append(pre);
  }

  function renderFrame(state) {
    const { episode, arm, events, index } = state;
    const event = events[index], frame = byId('frame');
    const heading = el('h3', event.step ? title(event.step.action) : event.label);
    heading.id = 'event-heading';
    frame.replaceChildren(heading);
    if (event.id === 'report') {
      frame.append(el('p', display(replay.report)));
      if (arm === 'hinted' && episode.hint) frame.append(el('p', 'File hint · ' + episode.hint));
    } else if (event.id === 'patch') {
      renderPatch(frame, episode.patch);
    } else if (event.id === 'checks') {
      const grade = episode.grade;
      const target = grade.target_passed ? 'The target export passed.' : 'The target export failed.';
      frame.append(el('p', 'The recorded fault was in the ' + replay.fault_kind + '. ' + target +
        ' Healthy endpoint regressions · ' + count(grade.regressions) + '.'));
      const rows = Object.entries(grade.checks).map(([name, check]) =>
        [checkNames[name] || title(name), count(check.passed) + ' / ' + count(check.total)]);
      frame.append(table('Recorded grader results', ['Check', 'Passed / tested'], rows));
    } else {
      if (event.step.path && !event.step.detail.includes(event.step.path)) frame.append(el('p', event.step.path));
      const pre = el('pre');
      pre.append(el('code', event.step.detail));
      frame.append(pre);
      if (event.step.matches?.length && !event.step.detail.includes(event.step.matches[0])) {
        frame.append(el('p', 'Recorded search matches'));
        const list = el('ul');
        for (const path of event.step.matches) list.append(el('li', path));
        frame.append(list);
      }
    }
  }

  let state;
  function setView(hash) {
    state = current(replay, hash);
    const { episode, events, index, agent, arm } = state;
    byId('agent').value = agent;
    byId('arm').value = arm;
    byId('event').replaceChildren(...events.map(event => new Option(event.label, event.id)));
    byId('event').value = events[index].id;
    byId('position').textContent = 'Event ' + (index + 1) + ' of ' + events.length;
    byId('previous').disabled = index === 0;
    byId('next').disabled = index === events.length - 1;
    byId('permalink').href = link(agent, arm, events[index].id);
    byId('run-outcome').textContent = (episode.success ? 'Repair passed' : 'Repair failed') +
      ' · ' + count(episode.actions) + ' actions';
    renderFrame(state);
  }
  function go(agent, arm, id) {
    const hash = link(agent, arm, id);
    history.replaceState(history.state, '', hash);
    setView(hash);
  }
  function switchRun() {
    const agent = byId('agent').value, arm = byId('arm').value;
    const next = eventsFor(replay.episodes[agent][arm]);
    const id = state.events[state.index].id;
    go(agent, arm, next.some(event => event.id === id) ? id : 'checks');
  }
  byId('agent').addEventListener('change', switchRun);
  byId('arm').addEventListener('change', switchRun);
  byId('event').addEventListener('change', () => go(state.agent, state.arm, byId('event').value));
  for (const [button, offset] of [['previous', -1], ['next', 1]]) {
    byId(button).addEventListener('click', () => go(state.agent, state.arm, state.events[state.index + offset].id));
  }
  function followHash() {
    if (location.hash === '#replay' || location.hash.startsWith('#replay/')) {
      setView(location.hash);
      byId('replay').scrollIntoView();
    }
  }
  window.addEventListener('hashchange', followHash);
  setView(location.hash);
  if (location.hash.startsWith('#replay/')) byId('replay').scrollIntoView();
})(typeof window === 'undefined' ? globalThis : window);
