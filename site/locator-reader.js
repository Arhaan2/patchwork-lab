/* Shared search, repair and navigation views for locator studies. */
(function (root) {
  'use strict';
  const agents = {frozen: 'Level-eight', fresh: 'Scale-trained'};
  const num = value => value.toLocaleString('en-US');
  const amount = (n, noun) => num(n) + ' ' + noun + (n === 1 ? '' : 's');
  const ratio = (n, total) => num(n) + ' / ' + num(total);

  function measures(scores, arms) {
    const locators = Object.keys(arms).map(arm => scores.locators[arm]);
    return [
      ['Group checks', ...locators.map(s => num(s.checks))],
      ['Checks per layout', ...locators.map(s => s.mean_checks.toFixed(3))],
      ['Exports found', ...locators.map(s => ratio(s.located, scores.layouts))],
      ...Object.entries(agents).map(([key, label]) => [
        label + ' pairs repaired', ...locators.map(s => ratio(s.repairs[key].pairs, scores.layouts))
      ]),
      ...Object.entries(agents).map(([key, label]) => [
        label + ' consumer regressions', ...locators.map(s => num(s.repairs[key].regressions))
      ])
    ];
  }

  function itinerary(replay) {
    const steps = Math.max(...Object.values(replay.locators).map(path => path.checks.length));
    const events = Array.from({length: steps}, (_, index) => ({
      hash: '#replay/check/' + (index + 1), label: 'Group check ' + (index + 1), check: index + 1
    }));
    events.push({hash: '#replay/selection', label: 'Export selection'});
    for (const [agent, label] of Object.entries(agents)) {
      events.push({hash: '#replay/repair/' + agent, label: label + ' repairs', agent});
    }
    return events;
  }

  const id = key => document.getElementById(key);
  const node = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  function showIds(panel, label, exports) {
    if (!exports) return;
    if (exports.length <= 8) {
      panel.append(node('p', label + ' · ' + exports.join(', ')));
      return;
    }
    const details = node('details');
    details.append(node('summary', label + ' (' + num(exports.length) + ')'),
      node('p', exports.join(', '), 'export-list'));
    panel.append(details);
  }

  function showCheck(panel, path, step) {
    if (!step) {
      panel.append(node('p', path.located && path.remaining === 1 ? 'Export isolated' : 'Search ended', 'choice-name'),
        node('p', 'Selected ' + path.export + ' after ' + amount(path.checks.length, 'check') + '.'));
      return;
    }
    panel.append(node('p', step.label, 'choice-name'));
    showIds(panel, 'Checked exports', step.tested_exports);
    const bar = node('div', null, 'partition');
    bar.setAttribute('aria-hidden', 'true');
    const values = node('dl', null, 'branch-totals');
    for (const [label, count, retained] of [
      ['Inside the group', step.tested_count, step.failed],
      ['Outside the group', step.complement_count, !step.failed]
    ]) {
      const piece = node('span', null, retained ? 'retained' : '');
      piece.style.flexGrow = count;
      bar.append(piece);
      const pair = node('div');
      pair.append(node('dt', label), node('dd', num(count)));
      values.append(pair);
    }
    panel.append(bar, values, node('p', (step.failed ? 'The group reproduced the failure.' : 'The group passed.') +
      ' Kept ' + amount(step.retained_count, 'export') + '.', 'result-line'));
    showIds(panel, 'Remaining exports', step.retained_exports);
  }

  function showRepair(panel, path, agent) {
    const members = path.agents[agent].members;
    const list = node('dl', null, 'member-result');
    for (const member of members) {
      list.append(node('dt', 'System ' + member.member.toUpperCase()));
      const grade = member.trace.at(-1)?.observation.data;
      const dd = node('dd');
      if (!member.localized) {
        dd.textContent = 'Search missed the export. Repair was unavailable.';
      } else if (grade && typeof grade.checks === 'number') {
        dd.textContent = (member.success ? 'Verified' : 'Failed') + ' · ' + member.scope + ' ' + member.edit + ' fix. ' +
          num(grade.checks - grade.failures) + ' of ' + amount(grade.checks, 'check') + ' passed. ' +
          amount(member.sibling_regressions, 'consumer regression') + '.';
      } else {
        dd.textContent = 'Repair ended without a verified patch.';
      }
      list.append(dd);
    }
    panel.append(list);
    if (members.some(m => m.trace.length)) {
      const details = node('details');
      details.append(node('summary', 'Recorded patch decisions'));
      for (const member of members.filter(m => m.trace.length)) {
        const final = member.trace.at(-1);
        details.append(node('p', 'System ' + member.member.toUpperCase()),
          node('pre', JSON.stringify({action: final.action, event: final.observation.event,
            success: member.success, source_after: final.observation.data.source_after}, null, 2)));
      }
      panel.append(details);
    }
  }


  function drawPaths(frame, replay, event, arms) {
    const pair = node('div', null, 'budget-options');
    for (const [arm, label] of Object.entries(arms)) {
      const path = replay.locators[arm], panel = node('div', null, 'branch-readout');
      panel.append(node('h4', label));
      if (event.check) showCheck(panel, path, path.checks[event.check - 1]);
      else if (event.agent) showRepair(panel, path, event.agent);
      else panel.append(node('p', path.export, 'choice-name'),
        node('p', (path.located ? 'Failing export confirmed' : 'Selected export was healthy') +
          ' after ' + amount(path.checks.length, 'check') + '. The selection was made from ' + amount(path.remaining, 'candidate') + '.'));
      pair.append(panel);
    }
    frame.append(pair);
    if (event.check) frame.append(node('p', 'The darker segment shows the retained candidates.', 'budget-scale'));
  }

  function startReplay(events, focusHash, feature, render) {
    const focus = events.findIndex(event => event.hash === focusHash);
    let active = focus;
    for (const [i, event] of events.entries()) {
      const option = node('option', event.label + (i === focus ? ' · ' + feature : ''));
      option.value = String(i);
      id('event').append(option);
    }
    function draw() {
      const event = events[active], frame = id('frame');
      frame.replaceChildren(node('h3', event.label));
      render(frame, event);
      id('position').textContent = 'Event ' + (active + 1) + ' of ' + events.length;
      id('event').value = String(active);
      id('prev').disabled = active === 0;
      id('next').disabled = active === events.length - 1;
      id('permalink').href = event.hash;
    }
    function seek(index) {
      active = index;
      history.replaceState(null, '', events[index].hash);
      draw();
    }
    function openHash() {
      if (location.hash !== '#replay' && !location.hash.startsWith('#replay/')) return;
      const requested = events.findIndex(event => event.hash === location.hash);
      active = requested < 0 ? focus : requested;
      draw();
      id('replay').scrollIntoView();
    }
    id('event').addEventListener('change', () => seek(Number(id('event').value)));
    id('prev').addEventListener('click', () => seek(active - 1));
    id('next').addEventListener('click', () => seek(active + 1));
    window.addEventListener('hashchange', openHash);
    id('reader').hidden = id('permalink').hidden = id('jump').hidden = false;
    draw();
    openHash();
  }

  const api = {agents, amount, num, ratio, id, node, measures, itinerary, drawPaths, startReplay};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PatchworkLocatorReader = api;
})(typeof window === 'undefined' ? globalThis : window);
