/* Read the matched three-locator studies and their selected episodes. */
(function (root) {
  'use strict';
  const reader = typeof module !== 'undefined' && module.exports ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const {num, amount, node, id} = reader;
  const arms = {guided: 'Clue-guided', guarded: 'Fallback', halving: 'Halving'};

  function depthRows(bounds, includeFailures = false) {
    const depths = [...new Set(Object.values(bounds).flatMap(row => Object.keys(row.depth_histogram).map(Number)))].sort((a, b) => a - b);
    const rows = Object.entries(arms).map(([key, label]) => {
      const bound = bounds[key];
      const worst = bound.max_checks == null ? '—' : num(bound.max_checks);
      const row = [label, num(bound.exports_verified), ...depths.map(depth => num(bound.depth_histogram[depth] || 0)), worst];
      if (includeFailures) row.push(num(bound.failed_layouts));
      return row;
    });
    return {depths, rows};
  }

  function eventsFor(replay) {
    if (!replay) return [];
    const events = reader.itinerary(replay);
    if (replay.slot && replay.locators.guided.located) events.unshift({hash: '#replay/assignment', label: 'Short-path assignment', assignment: true});
    if (replay.failure?.phase === 'bound') events.unshift({hash: '#replay/bound', label: 'Bound failure', bound: true});
    return events;
  }

  function countSummary(replay) {
    return Object.entries(arms).map(([key,label]) => label + ' used ' + amount(replay.locators[key].checks.length, 'check')).join(' · ') + '.';
  }

  function featuredEvent(replay) {
    const fail = replay?.failure;
    if (fail?.phase === 'bound') return {label: 'bound failure', hash: '#replay/bound', reason: arms[fail.locator] + ' failed the exhaustive target check.'};
    if (fail?.phase === 'location') return {label: 'search failure', hash: '#replay/selection', reason: arms[fail.locator] + ' failed to isolate the failing export.'};
    if (fail?.phase === 'repair') return {label: 'repair failure', hash: '#replay/repair/' + fail.agent,
      reason: 'The ' + reader.agents[fail.agent].toLowerCase() + ' agent failed verification for system ' + fail.member.toUpperCase() + ' under ' + arms[fail.locator].toLowerCase() + '.'};
    if (!replay) return null;
    const pilot = replay.selection === 'first_win';
    return {label: pilot ? 'first win' : 'first cost difference',
      hash: replay.focus_check ? '#replay/check/' + replay.focus_check : '#replay/selection', reason: countSummary(replay)};
  }

  function fallbackRows(comparisons) {
    return ['guided', 'halving'].map(arm => {
      const row = comparisons[arm + '_vs_guarded'];
      return [arms[arm], num(row.total_saved), [row.fewer, row.equal, row.more].map(num).join(' / '),
        row.mean_saved.toFixed(4), row.interval.lower.toFixed(4) + ' to ' + row.interval.upper.toFixed(4)];
    });
  }

  function headline(paired) {
    if (paired.total_saved === 0) return 'Clue-guided halving and fallback used the same total number of checks.';
    const change = paired.total_saved > 0 ? ' fewer' : ' more';
    const count = Math.abs(paired.total_saved);
    return 'Clue-guided halving used ' + num(count) + change + (count === 1 ? ' check' : ' checks') + ' than fallback.';
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {arms, depthRows, eventsFor, featuredEvent, fallbackRows, headline};
  if (typeof document === 'undefined') return;
  const scaled = Boolean(root.PATCHWORK_MEMBERSHIP_SCALE);
  if (location.hostname === 'arhaan2.github.io') {
    for (const link of document.querySelectorAll('[data-record]')) {
      link.href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/' + (scaled ? 'membership-scale' : 'membership') + '-v1.json';
    }
  }
  const data = root.PATCHWORK_MEMBERSHIP_SCALE || root.PATCHWORK_MEMBERSHIP;
  if (!data) return;
  const {scores, config, replay} = data;
  function fillRows(key, rows) {
    for (const [label, ...cells] of rows) {
      const row = node('tr'), head = node('th', label);
      head.scope = 'row';
      row.append(head, ...cells.map(value => node('td', value)));
      id(key).append(row);
    }
  }
  const measureRows = reader.measures(scores, arms);
  if (scaled) {
    for (const [agent, label] of Object.entries(reader.agents)) {
      measureRows.push([label + ' member repairs', ...Object.keys(arms).map(arm => {
        const repair = scores.locators[arm].repairs[agent];
        return reader.ratio(repair.verified, repair.episodes);
      })]);
    }
  }
  fillRows('measures', measureRows);
  id('manifest').textContent = amount(scores.layouts, 'fresh layout') + ' · seeds ' + config.test_seed_range.join('–') +
    '. Each frozen agent attempts both systems in every pair.';
  const paired = scores.paired.guided_vs_guarded;
  id('net').textContent = headline(paired);
  for (const key of ['fewer', 'equal', 'more']) id(key).textContent = num(paired[key]);
  id('interval').textContent = 'Mean savings were ' + paired.mean_saved.toFixed(3) + ' checks per layout. The paired 95% bootstrap interval runs from ' +
    paired.interval.lower.toFixed(3) + ' to ' + paired.interval.upper.toFixed(3) + '.';
  if (scaled) {
    fillRows('comparisons', fallbackRows(scores.paired));
    id('sampling').textContent = 'Each layout contributes fallback checks minus the other locator’s checks. The 95% interval resamples these paired differences ' +
      num(paired.interval.replicates) + ' times with seed ' + paired.interval.seed + '. Mean savings and both interval endpoints are checks per layout.';
    id('criterion').textContent = 'The repeatability criterion requires the guided interval to be above zero, every export to be reachable within ten checks, and all repairs to pass without consumer regressions. ' +
      (scores.repeatable_savings ? 'The run met this criterion.' : 'The run fell short of this criterion.');
  } else {
    const comparisons = [['guided_vs_guarded', 'Clue-guided vs fallback'], ['guided_vs_halving', 'Clue-guided vs halving'], ['guarded_vs_halving', 'Fallback vs halving']];
    fillRows('comparisons', comparisons.map(([key, label]) => {
      const row = scores.paired[key];
      return [label, num(row.total_saved), [row.fewer, row.equal, row.more].map(num).join(' / ')];
    }));
  }
  const {depths, rows} = depthRows(scores.bound, scaled);
  const headings = ['Locator', 'Targets verified', ...depths.map(n => amount(n, 'check')), 'Worst case'];
  if (scaled) headings.push('Failed layouts');
  for (const label of headings) {
    const head = node('th', label);
    head.scope = 'col';
    id('depth-head').append(head);
  }
  fillRows('depths', rows);
  const certificates = Object.values(scores.bound);
  const verified = certificates.reduce((sum, bound) => sum + bound.exports_verified, 0);
  const expected = scores.layouts * config.exports_per_layout * certificates.length;
  const complete = certificates.every(bound => !bound.failed_layouts) && verified === expected;
  const worst = Math.max(...certificates.map(bound => bound.max_checks || 0));
  id('bound-summary').textContent = complete ? 'All ' + num(expected) + ' possible targets across the three locators reached the correct export. The longest search took ' +
    amount(worst, 'check') + ' against a budget of ' + num(config.group_budget) + '.' :
    'The verifier certified ' + num(verified) + ' of ' + num(expected) + ' target searches. At least one layout failed verification.';
  id('scores').hidden = false;
  id('fallback').hidden = true;
  if (!replay) {
    id('reason').textContent = scaled ? 'Every layout passed and the three check counts matched on every layout.' :
      'Across these layouts, no fully repaired pair used fewer checks with clue-guided halving than with fallback.';
    return;
  }

  function showAssignment(frame) {
    const slot = replay.slot;
    frame.append(node('p', replay.clue.label));
    if (replay.clue.signal === 'none') frame.append(node('p', 'With no batch clue the locator kept the manifest order.'),
      node('p', 'The selected export was ' + slot.export + '.'));
    else frame.append(node('p', 'Before the first check, the locator ranked exports by the frozen clue weights. ' +
      num(slot.clue_members_in_short_slots) + ' of the ' + num(slot.cohort_count) + ' exports named by the clue received a short path. Manifest order broke ties.'),
      node('p', 'The selected export ' + slot.export + (slot.clue_member ? ' belonged to that group.' : ' fell outside that group.')));
    const chart = node('div', null, 'assignment');
    for (const [label, position, depth] of [['Manifest order', slot.manifest_position, slot.manifest_depth],
      ['Clue-guided order', slot.guided_position, slot.guided_depth]]) {
      const column = node('div'), steps = node('div', null, 'steps');
      steps.setAttribute('aria-hidden', 'true');
      for (let i = 0; i < config.group_budget; i++) steps.append(node('i', null, i >= depth ? 'spare' : ''));
      column.append(node('h4', label), steps, node('p', 'Position ' + num(position) + ' of ' + num(config.exports_per_layout) +
        ' · ' + amount(depth, 'check') + ' to isolate this export.'));
      chart.append(column);
    }
    frame.append(chart);
    const details = node('details');
    details.append(node('summary', 'Exports assigned to the short paths'),
      node('p', num(slot.clue_members_in_short_slots) + ' of the ' + num(slot.short_slots) + ' assigned exports belonged to the group named by the clue.'),
      node('p', slot.short_slot_exports.join(', '), 'export-list'));
    frame.append(details);
  }

  const feature = featuredEvent(replay);
  if (scaled) {
    id('replay-title').textContent = replay.failure ? 'First failure' : 'First difference in checks';
    id('reason').textContent = 'Layout ' + replay.seed + '. ' + feature.reason +
      (replay.failure ? '' : ' Both agents verified both repairs under every locator.');
    id('jump').textContent = 'Replay the ' + (replay.failure ? 'first failure' : 'first difference');
    id('featured').textContent = 'Featured event';
  } else {
    id('reason').textContent = 'Layout ' + replay.seed + '. Clue-guided halving isolated ' + replay.slot.export +
      ' in ' + amount(replay.locators.guided.checks.length, 'check') + '. Fallback needed ' +
      num(replay.locators.guarded.checks.length) + '. Both frozen agents verified both repairs.';
  }
  reader.startReplay(eventsFor(replay), feature.hash, feature.label, (frame, event) => {
    if (event.bound) {
      frame.append(node('p', feature.reason), node('p', replay.failure.message));
      if (replay.failure.witness) frame.append(node('pre', JSON.stringify(replay.failure.witness, null, 2)));
      return;
    }
    if (event.assignment) {
      showAssignment(frame);
      return;
    }
    if (event.check) {
      frame.append(node('p', replay.clue.label));
      if (event.check === replay.focus_check && replay.slot && replay.locators.guided.located) {
        const link = node('a', 'Inspect the short-path assignment');
        link.href = '#replay/assignment';
        frame.append(node('p', 'The guided locator assigned ' + replay.slot.export + ' to a ' + replay.slot.guided_depth +
          '-check path. Fallback used ' + amount(replay.locators.guarded.checks.length, 'check') + ' to isolate it.'), link);
      }
    }
    reader.drawPaths(frame, replay, event, arms);
  });
})(typeof window === 'undefined' ? globalThis : window);
