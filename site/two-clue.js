/* Compare two fixed locator policies on the same synthetic retention batches. */
(function (root) {
  'use strict';
  const reader = typeof module !== 'undefined' && module.exports ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const {amount, id, node, num, ratio} = reader;
  const arms = {one: 'One clue', two: 'Two clues'};
  const assignment = {hash: '#replay/assignment', label: 'Short-path assignment', assignment: true};

  function eventsFor(replay) {
    return replay ? [assignment, ...reader.itinerary(replay)] : [];
  }

  function headline(saved) {
    if (saved === 0) return 'Both locators used the same total number of checks.';
    const difference = Math.abs(saved);
    return 'The two-clue locator used ' + num(difference) + (saved > 0 ? ' fewer ' : ' more ') +
      (difference === 1 ? 'check' : 'checks') + ' across the held-out pairs.';
  }

  function drawAssignment(frame, data) {
    const {cohorts, slot, clue, secondary_clue: second} = data.replay;
    frame.append(node('p', 'The failing export was ' + slot.export + '. Each locator assigned the 24 nine-check paths before it ran a group check.'));
    const chart = node('div', null, 'assignment');
    for (const [key, title] of Object.entries(arms)) {
      const position = slot[key], card = node('section'), bars = node('div', null, 'steps');
      bars.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < data.config.group_budget; i++) bars.append(node('i', null, i < position.depth ? '' : 'spare'));
      card.append(node('h4', title), node('strong', amount(position.depth, 'check')), bars,
        node('p', 'Rank ' + num(position.rank) + ' of ' + num(data.config.exports_per_layout) + ' · ' + (position.short ? 'inside' : 'outside') + ' the first 24.'));
      chart.append(card);
    }
    frame.append(chart);
    const signals = node('dl', null, 'evidence');
    for (const [label, report, member] of [['First report', clue, slot.two.primary_member], ['Second report', second, slot.two.secondary_member]]) {
      const item = node('div');
      item.append(node('dt', label), node('dd', report.label));
      if (report.signal !== 'none') item.append(node('dd', num(cohorts[report.signal].length) + ' exports in this group. ' +
        (member ? 'The failing export was in it.' : 'The failing export was outside it.')));
      signals.append(item);
    }
    frame.append(signals);
    if (second.signal !== 'none') {
      const key = [slot.two.primary_member, slot.two.secondary_member].map(Number).join('');
      const row = data.secondary_locator.groups[clue.signal][key];
      const joined = slot.two.short_slot_exports.filter(item => !slot.one.short_slot_exports.includes(item));
      frame.append(node('p', 'Among calibration batches with this primary signal and the same group memberships, ' + num(row.flagged) + ' of ' +
        num(row.batches) + ' produced the second report. The locator multiplied this export’s first-clue weight by the smoothed likelihood ' +
        slot.two.secondary_likelihood.join('/') + ' and ranked all exports again. ' + amount(joined.length, 'export') + ' entered the short paths.', 'reason'));
    }
    const details = node('details');
    details.append(node('summary', 'Compare group members, weights and short paths'));
    for (const report of [clue, second].filter(report => report.signal !== 'none')) {
      details.append(node('h4', report.signal === 'schedule' ? 'Schedule group' : 'Revision group'), node('p', cohorts[report.signal].join(', '), 'export-list'));
    }
    for (const [key, label] of Object.entries(arms)) {
      details.append(node('h4', label + ' · weight ' + slot[key].combined_weight.join('/') + ' · tree position ' + num(slot[key].position)),
        node('p', 'Exports assigned a nine-check path'), node('p', slot[key].short_slot_exports.join(', '), 'export-list'));
    }
    frame.append(details);
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {arms, eventsFor, headline};
  if (typeof document === 'undefined') return;
  const data = root.PATCHWORK_TWO_CLUE;
  if (!data) return;
  const {scores, config, secondary_locator: model, replay} = data;
  function fillRows(key, rows) {
    for (const [name, ...cells] of rows) {
      const row = node('tr'), heading = node('th', name);
      heading.scope = 'row';
      row.append(heading, ...cells.map(value => node('td', value)));
      id(key).append(row);
    }
  }
  if (location.hostname === 'arhaan2.github.io') document.querySelector('[data-record]').href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/two-clue-v1.json';
  id('manifest').textContent = amount(scores.layouts, 'held-out pair') + ' · seeds ' + config.test_seed_range.join('–') +
    '. Each locator searches the same batch. Both frozen repair agents then patch systems A and B.';
  fillRows('measures', reader.measures(scores, arms));
  const movement = scores.movements, paired = scores.paired;
  id('net').textContent = headline(paired.total_saved);
  for (const key of ['promotions', 'unchanged', 'demotions']) id(key).textContent = num(movement[key]);
  id('interval').textContent = 'A promotion takes the failing export from ten checks to nine. A demotion adds a check. Mean savings were ' + paired.mean_saved.toFixed(3) +
    ' checks per pair, with a paired 95% bootstrap interval of ' + paired.interval.lower.toFixed(3) + ' to ' + paired.interval.upper.toFixed(3) + '.';
  id('absent').textContent = 'A second report appeared on ' + num(movement.secondary_present) + ' layouts. Without it, the full search paths matched on ' +
    ratio(movement.absent_path_agreements, movement.secondary_absent) + ' layouts.';
  id('calibration').textContent = 'The locator learned from ' + amount(model.training.layouts, 'separate training layout') + ' (seeds ' + model.training.seed_range.join('–') +
    '). Ordinary group checks identified the training target, and the second-clue weights were frozen before this pilot.';
  const bounds = Object.values(scores.bound);
  const depths = [...new Set(bounds.flatMap(b => Object.keys(b.depth_histogram).map(Number)))].sort((a, b) => a - b);
  for (const text of ['Locator', 'Targets verified', ...depths.map(d => amount(d, 'check')), 'Worst case']) {
    const head = node('th', text);
    head.scope = 'col';
    id('depth-head').append(head);
  }
  fillRows('depths', Object.entries(arms).map(([key, label]) => {
    const b = scores.bound[key];
    return [label, num(b.exports_verified), ...depths.map(d => num(b.depth_histogram[d] || 0)), b.max_checks == null ? '—' : num(b.max_checks)];
  }));
  const expected = config.exports_per_layout * scores.layouts;
  const passed = bounds.every(b => b.exports_verified === expected && !b.failed_layouts && b.max_checks <= config.group_budget);
  id('bound-summary').textContent = passed ? 'Each locator reached the correct export within ' + amount(config.group_budget, 'check') + ' on all ' +
    num(expected) + ' possible targets.' : 'At least one locator fell short of full coverage within the check budget.';
  id('scores').hidden = false;
  id('fallback').hidden = true;
  if (!replay) {
    id('reason').textContent = 'The failing export stayed at the same search depth on every held-out pair. No promotion or demotion was recorded.';
    return;
  }
  id('replay-title').textContent = 'First ' + replay.change;
  id('jump').textContent = 'Replay the first ' + replay.change;
  id('reason').textContent = 'Layout ' + replay.seed + ' · ' + replay.target_export + ' moved from ' + replay.slot.one.depth + ' to ' +
    amount(replay.slot.two.depth, 'check') + ' when the locator read the second report.';
  reader.startReplay(eventsFor(replay), assignment.hash, 'first ' + replay.change, (frame, event) => {
    if (event.assignment) return drawAssignment(frame, data);
    reader.drawPaths(frame, replay, event, arms);
  });
})(typeof window === 'undefined' ? globalThis : window);
