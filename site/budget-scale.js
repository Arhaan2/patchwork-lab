/* Replay the measured fallback and halving searches for their featured layout. */
(function (root) {
  'use strict';
  const reader = typeof module !== 'undefined' && module.exports ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const {agents, num, amount, id, node, itinerary} = reader;
  const arms = {guarded: 'Fallback', halving: 'Halving'};
  const measures = scores => reader.measures(scores, arms);

  function featuredHash(replay) {
    if (replay.focus_check != null) return '#replay/check/' + replay.focus_check;
    if (replay.failure?.phase === 'repair') return '#replay/repair/' + replay.failure.agent;
    return '#replay/selection';
  }

  function selectionCause(replay) {
    if (replay.selection === 'first_safe_saving') {
      return 'First safe saving. The fallback finished ' + amount(replay.checks_saved, 'check') +
        ' earlier than halving. Both locators isolated the same export.';
    }
    const fail = replay.failure;
    return fail.phase === 'repair'
      ? 'First failure. The ' + agents[fail.agent].toLowerCase() + ' agent failed to repair system ' +
        fail.member.toUpperCase() + ' after ' + arms[fail.locator].toLowerCase() + ' selected an export.'
      : 'First failure. ' + arms[fail.locator] + ' ended the search without isolating the failing export.';
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = {measures, featuredHash, itinerary, selectionCause};
  if (typeof document === 'undefined') return;
  if (location.hostname === 'arhaan2.github.io') {
    for (const link of document.querySelectorAll('[data-record]')) {
      link.href = 'https://github.com/Arhaan2/patchwork-lab/blob/main/benchmarks/budget-scale-v1.json';
    }
  }
  const data = root.PATCHWORK_BUDGET_SCALE;
  if (!data) return;
  const scores = data.scores, paired = scores.paired;
  for (const [label, fallback, halving] of measures(scores)) {
    const row = node('tr'), heading = node('th', label);
    heading.scope = 'row';
    row.append(heading, node('td', fallback), node('td', halving));
    id('measures').append(row);
  }
  id('manifest').textContent = amount(scores.layouts, 'layout') + ' · seeds ' + data.config.test_seed_range.join('–');
  id('net').textContent = paired.total_saved === 0 ? 'The locators used the same total number of checks.'
    : 'The fallback ' + (paired.total_saved > 0 ? 'saved ' : 'spent an extra ') +
      amount(Math.abs(paired.total_saved), 'check') + ' overall.';
  for (const change of ['fewer', 'equal', 'more']) id(change).textContent = num(paired[change]);
  const ci = paired.interval;
  id('uncertainty').textContent = 'Mean savings were ' + paired.mean_saved.toFixed(4) +
    ' checks per layout. The paired 95% interval runs from ' + ci.lower.toFixed(4) + ' to ' + ci.upper.toFixed(4) + '.';
  id('sampling').textContent = 'Each layout contributes halving checks minus fallback checks. The bootstrap resamples these paired differences ' +
    num(ci.replicates) + ' times using seed ' + ci.seed + '.';
  id('scores').hidden = false;
  id('fallback').hidden = true;

  const replay = data.replay;
  if (!replay) {
    id('reason').textContent = 'All repairs passed and no layout had a safe clue choice that saved a check.';
    return;
  }
  const feature = replay.selection === 'first_safe_saving' ? 'first safe saving' : 'first failure';
  id('reason').textContent = 'Layout ' + replay.seed + '. ' + selectionCause(replay);
  id('jump').textContent = 'Replay the ' + feature;
  id('featured').textContent = 'Return to ' + feature;
  reader.startReplay(itinerary(replay), featuredHash(replay), feature, (frame, event) => {
    if (event.check) {
      const checks = Object.values(replay.locators).map(p => p.checks[event.check - 1]).filter(Boolean);
      const sample = checks[0];
      frame.append(node('p', replay.clue.label),
        node('p', 'After this check, ' + amount(sample.checks_left_after, 'check') +
          (sample.checks_left_after === 1 ? ' remains' : ' remain') + '. Either answer can leave at most ' +
          amount(sample.capacity, 'export') + '.'));
      if (event.hash === featuredHash(replay) && replay.selection === 'first_safe_saving') {
        frame.append(node('p', 'Both locators start this check with the same ' + amount(sample.before_count, 'candidate') +
          '. The fallback follows the clue because both branches of its proposed group fit the remaining budget.'));
      }
    }
    reader.drawPaths(frame, replay, event, arms);
  });
})(typeof window === 'undefined' ? globalThis : window);
