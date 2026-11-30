/* Read every group and repair outcome from the recorded fallback pilot. */
(function (root) {
  'use strict';
  const number = value => value.toLocaleString('en-US');
  const ratio = (count, total) => number(count) + ' / ' + number(total);
  const agents = {frozen: 'Level-eight', fresh: 'Scale-trained'};

  function scoreRows(scores) {
    const both = [scores.locators.guarded, scores.locators.halving];
    return [
      ['Group checks', ...both.map(row => number(row.checks))],
      ['Mean per pair', ...both.map(row => (row.checks / scores.layouts).toFixed(2))],
      ['Exports found', ...both.map(row => ratio(row.located, scores.layouts))],
      ...Object.entries(agents).map(([agent, label]) => [
        label + ' pairs repaired', ...both.map(row => ratio(row.repairs[agent].pairs, scores.layouts))
      ])
    ];
  }

  function replayEvents(replay) {
    return [...replay.checks.map(check => ({
      hash: '#replay/check/' + check.check,
      label: 'Group check ' + check.check + (check.check === replay.check ? ' · first rejection' : ''),
      check
    })), {hash: '#replay/selection', label: 'Export selection and repairs'}];
  }

  function selectedIndex(events, replay, hash) {
    const index = events.findIndex(event => event.hash === hash);
    return index < 0 ? events.findIndex(event => event.check?.check === replay.check) : index;
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {scoreRows, replayEvents, selectedIndex};
  if (typeof document === 'undefined') return;
  if (location.protocol !== 'file:') {
    for (const link of document.querySelectorAll('[data-record]')) {
      link.href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/budget-v1.json';
    }
  }
  if (!root.PATCHWORK_BUDGET) return;
  const data = root.PATCHWORK_BUDGET;
  const id = key => document.getElementById(key);
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text != null) element.textContent = text;
    if (className) element.className = className;
    return element;
  };

  function table(caption, columns, rows) {
    const element = node('table');
    element.append(node('caption', caption, 'sr-only'));
    const header = element.createTHead().insertRow();
    for (const title of columns) {
      const th = node('th', title);
      th.scope = 'col';
      header.append(th);
    }
    const body = element.createTBody();
    for (const [label, ...values] of rows) {
      const row = body.insertRow(), th = node('th', label);
      th.scope = 'row';
      row.append(th, ...values.map(value => node('td', value)));
    }
    return element;
  }

  for (const [split, label] of [['original', 'Original pairs'], ['fresh', 'Fresh pairs']]) {
    const scores = data.scores[split], panel = node('section', null, 'scale-panel');
    const [start, end] = data.config[split + '_seed_range'];
    const saved = scores.checks_saved;
    const cost = saved === 0 ? 'Both locators used the same total number of checks.'
      : 'The fallback used ' + number(Math.abs(saved)) + (saved > 0 ? ' fewer' : ' more') +
        (Math.abs(saved) === 1 ? ' check' : ' checks') + ' than halving.';
    panel.append(node('h2', label),
      node('p', number(scores.layouts) + ' paired layouts · seeds ' + start + '–' + end, 'scale-note'),
      table(label + ' search and repair outcomes', ['Measure', 'Fallback', 'Halving'], scoreRows(scores)),
      node('p', cost, 'cost'));
    if (split === 'original') {
      const earlier = scores.unguarded;
      panel.append(node('p', 'The fallback recovered ' + ratio(earlier.recovered_seeds.length, earlier.missed_seeds.length) +
        ' exports missed by the original clue-guided locator.', 'scale-note'));
    } else {
      panel.append(node('p', (data.scale_criterion_met ? 'The pilot met' : 'The pilot fell short of') +
        ' the scaling criterion of fewer checks and all pairs repaired by each agent.', 'scale-note'));
    }
    id('scores').append(panel);
  }
  id('scores').hidden = false;
  id('fallback').hidden = true;

  const replay = data.replay;
  if (!replay) {
    id('layout').textContent = 'Every preferred group fit the remaining budget across both sets of pairs.';
    id('jump-to-replay').hidden = true;
    return;
  }
  const events = replayEvents(replay);
  let active = selectedIndex(events, replay, location.hash);
  const formatExports = count => number(count) + (count === 1 ? ' export' : ' exports');

  function branchBar(label, count, capacity, maximum) {
    const bar = node('div', null, 'budget-bar');
    const name = node('div');
    name.append(node('span', label), node('strong', number(count)));
    const track = node('div', null, 'budget-track');
    track.setAttribute('aria-hidden', 'true');
    const amount = node('span'), limit = node('i');
    amount.style.width = (100 * count / maximum) + '%';
    if (count > capacity) amount.className = 'over-capacity';
    limit.style.left = 'min(calc(100% - 2px), ' + (100 * capacity / maximum) + '%)';
    track.append(amount, limit);
    bar.append(name, track);
    return bar;
  }

  function groupPanel(label, group, capacity, maximum) {
    const panel = node('div');
    const over = Math.max(group.tested_count, group.complement_count) - capacity;
    panel.append(node('span', label, 'budget-role'), node('h4', group.label),
      branchBar('Failure inside group', group.tested_count, capacity, maximum),
      branchBar('Failure outside group', group.complement_count, capacity, maximum),
      node('p', over > 0 ? 'Larger branch exceeds capacity by ' + formatExports(over) + '.'
        : 'Both branches fit within capacity.', 'budget-reason'));
    return panel;
  }

  function showCheck(frame, current) {
    const rejected = current.check === replay.check;
    const after = data.config.group_budget - current.check, capacity = 2 ** after;
    const maximum = Math.max(capacity, current.tested_count + current.complement_count);
    const panels = node('div', null, 'budget-options');
    frame.append(node('h3', rejected ? 'The first rejected group' : 'Group check ' + current.check));
    if (rejected) frame.append(node('p', replay.clue.label));
    frame.append(node('p', number(after) + (after === 1 ? ' check remains' : ' checks remain') +
      ' after this choice. Each possible answer must leave at most ' + formatExports(capacity) + '.'));
    if (rejected) panels.append(groupPanel('Proposed and rejected', replay.proposed, capacity, maximum));
    panels.append(groupPanel(rejected ? 'Checked instead' : 'Group checked', current, capacity, maximum));
    frame.append(panels,
      node('p', 'The vertical mark shows the remaining capacity of ' + formatExports(capacity) + '.', 'budget-scale'),
      node('p', (current.failed ? 'The checked group contained the failure.' : 'Every export in the checked group passed.') +
        ' The locator retained ' + formatExports(current.retained_count) + '.', 'budget-result'));
  }

  function showSelection(frame) {
    frame.append(node('h3', 'Export selection and repairs'),
      node('p', 'After ' + number(replay.checks.length) + ' group checks the locator selected ' +
        replay.export + '. ' + (replay.located ? 'The retention check confirmed the failure.' : 'The retention check passed.')),
      table('Frozen repair agents on this layout', ['Repair agent', 'Systems repaired', 'Consumer regressions'],
        Object.entries(agents).map(([key, label]) => {
          const result = replay.repairs[key];
          return [label, ratio(result.verified, result.episodes), number(result.regressions)];
        })));
  }

  for (const [i, event] of events.entries()) {
    const option = node('option', event.label);
    option.value = String(i);
    id('event').append(option);
  }
  id('layout').textContent = 'Layout ' + replay.seed + ' · ' + (replay.split === 'original' ? 'original' : 'fresh') +
    ' pairs · the first rejection occurred at check ' + replay.check + '.';
  function draw() {
    const event = events[active], frame = id('frame');
    frame.replaceChildren();
    if (event.check) showCheck(frame, event.check);
    else showSelection(frame);
    id('event').value = String(active);
    id('position').textContent = 'Event ' + (active + 1) + ' of ' + events.length;
    id('prev').disabled = active === 0;
    id('next').disabled = active === events.length - 1;
    id('permalink').href = event.hash;
  }
  function seek(index) {
    active = index;
    history.replaceState(null, '', events[active].hash);
    draw();
  }
  id('event').addEventListener('change', () => seek(Number(id('event').value)));
  id('prev').addEventListener('click', () => seek(active - 1));
  id('next').addEventListener('click', () => seek(active + 1));
  function openHash() {
    if (location.hash !== '#replay' && !location.hash.startsWith('#replay/')) return;
    active = selectedIndex(events, replay, location.hash);
    draw();
    id('replay').scrollIntoView();
  }
  window.addEventListener('hashchange', openHash);
  id('reader').hidden = id('permalink').hidden = false;
  draw();
  openHash();
})(typeof window === 'undefined' ? globalThis : window);
