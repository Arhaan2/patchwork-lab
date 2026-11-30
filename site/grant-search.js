/* Scorecards for the manifest-choice and scale experiments. Both share the source replay. */
(function (root) {
  'use strict';
  const choice = root.GRANT_CHOICE_STUDY;
  const data = choice || root.GRANT_SCALE_STUDY;
  if (!data) return;
  const {summary, replay} = data;
  const labels = {halving: 'Full halving', unnamed: 'Full halving', named: 'Named control', manifest: 'Manifest rule', learned: 'Learned search'};
  const order = choice ? ['halving', 'manifest', 'learned'] : ['unnamed', 'named', 'manifest', 'learned'];

  function renderScores({el, table, agents, count, ratio}) {
    const board = document.getElementById('score-tables');
    const arms = order.filter(arm => Object.hasOwn(replay.episodes[replay.agent], arm));
    const n = summary.pairs * 2;
    const cols = ['Search method', 'Pairs repaired', 'Endpoint calls per episode', 'Group checks per episode'];
    const renderRows = score => arms.map(arm => {
      const s = score[arm];
      return [labels[arm], ratio(s.pairs, summary.pairs), count(s.endpoint_executions / n), count(s.mean_group_checks)];
    });
    // Combine display only when every measured statistic for every arm is identical.
    const same = arms.every(arm => JSON.stringify(summary.agents.frozen[arm]) === JSON.stringify(summary.agents.fresh[arm]))
      && JSON.stringify(summary.agents.frozen.savings) === JSON.stringify(summary.agents.fresh.savings);
    const shown = same ? [['frozen', 'Both repair agents, scored separately']] : Object.entries(agents);
    for (const [key, name] of shown) {
      const score = summary.agents[key];
      const panel = el('div');
      panel.className = 'score search-score';
      panel.append(table(name, cols, renderRows(score)));
      if (score.learned && score.manifest) {
        const delta = score.manifest.endpoint_executions - score.learned.endpoint_executions;
        const text = delta === 0 ? 'The learned search and manifest rule used the same total number of endpoint calls.'
          : 'The learned search used ' + count(Math.abs(delta)) + (delta > 0 ? ' fewer' : ' more') +
            ' endpoint calls than the manifest rule across ' + count(n) + ' episodes per agent.';
        const more = score.savings?.manifest?.pairs_costlier;
        panel.append(el('p', text + (Number.isInteger(more)
          ? ' It used more calls on ' + count(more) + ' of ' + count(summary.pairs) + ' matched pairs.' : '')));
      }
      const detail = el('details');
      detail.className = 'method';
      detail.append(el('summary', 'View search costs and repair checks'));
      const metrics = [
        ['Endpoint calls', s => count(s.endpoint_executions)],
        ['Most group checks', s => count(s.max_group_checks)],
        ['Located export', s => ratio(s.located, n)],
        ['Correct fault layer', s => ratio(s.correct_layer, n)],
        ['Mean source reads', s => count(s.mean_reads)],
        ['Mean repair actions', s => count(s.mean_actions)],
        ['Healthy endpoint regressions', s => count(s.regressions)]
      ];
      const costs = table('Measured outcomes', ['Measure', ...arms.map(arm => labels[arm])],
        metrics.map(([title, fn]) => [title, ...arms.map(arm => fn(score[arm]))]));
      const wrap = el('div');
      wrap.className = 'wide-table';
      wrap.append(costs);
      detail.append(wrap);
      const savings = score.savings?.manifest;
      if (savings && Number.isInteger(savings.pairs_saved)) {
        detail.append(el('p', 'Against the manifest rule, the learned search used fewer endpoint calls in ' +
          count(savings.pairs_saved) + ' pairs, the same number in ' + count(savings.pairs_tied) +
          ', and more in ' + count(savings.pairs_costlier) + '.'));
      }
      panel.append(detail);
      board.append(panel);
    }
    const bounds = summary.bound_by_arm || summary.bound;
    if (bounds) {
      const lines = arms.filter(arm => bounds[arm]?.positions > 0).map(arm => {
        const item = bounds[arm];
        return labels[arm] + ' reached all ' + count(item.positions) + ' possible target positions in at most ' +
          count(item.max_checks ?? item.max_group_checks) + ' checks.';
      });
      document.getElementById('coverage').textContent = lines.join(' ');
    }
    if (summary.training?.pairs && choice) {
      const note = el('p', 'On ' + count(summary.training.pairs) + ' separate training pairs, the locator compared ' +
        count(summary.training.candidates.length) + ' group sizes and selected a target fraction of 1/' +
        summary.training.denominator + ' of the remaining eligible exports. Each split is adjusted so both outcomes fit the remaining check budget.');
      document.getElementById('coverage').before(note);
    }
  }
  root.GRANT_SEARCH_VIEW = {data, labels, renderScores};
})(typeof window === 'undefined' ? globalThis : window);
