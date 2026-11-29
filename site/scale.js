/* Render published measurements and the four recorded runs on a single test layout. */
(function (root) {
  'use strict';
  const policies = ['frozen', 'fresh'];
  const names = {frozen: 'Frozen level eight', fresh: 'Freshly trained'};
  const splits = {train: 'Training', validation: 'Validation', test: 'Held-out test'};
  const format = new Intl.NumberFormat('en-US');
  const n = value => format.format(value);
  const ratio = (value, total) => n(value) + ' / ' + n(total);
  const system = member => 'System ' + member.toUpperCase();

  function initialEvent(replay) {
    const fail = replay.first_failure;
    if (!fail) return {agent: 'frozen', member: 'a', index: 9};
    return {agent: fail.agent, member: fail.member,
      index: fail.reason === 'behavioral checks or citations' ? 10 : fail.level};
  }
  function hashFor({agent, member, index}) {
    return '#replay/' + agent + '/' + member + '/' + (index + 1);
  }
  function parseEvent(hash, replay) {
    const match = /^#replay\/(frozen|fresh)\/(a|b)\/(\d+)$/.exec(hash);
    if (!match || +match[3] < 1 || +match[3] > 11) return initialEvent(replay);
    return {agent: match[1], member: match[2], index: Number(match[3]) - 1};
  }
  function scores(summary) {
    const rows = [
      ['Eight records cited in order', 'route_correct', 'episodes'],
      ['Correct patch scope', 'owner_correct', 'episodes'],
      ['Correct source edit', 'edit_correct', 'episodes'],
      ['Verified repairs', 'full_repairs', 'episodes'],
      ['Behavioral checks failed', 'failed_checks', 'checks'],
      ['Active rule’s consumer contracts passed', 'consumers_passed', 'consumers_checked'],
      ['Healthy consumer regressions', 'sibling_regressions']
    ];
    return rows.map(([label, key, total]) => [label, ...policies.map(agent => {
      const value = summary.policies[agent];
      return total ? ratio(value[key], value[total]) : n(value[key]);
    })]);
  }
  function selectionText(data) {
    const {seed, first_failure: fail} = data.replay;
    if (fail) {
      const split = fail.split === 'validation' ? 'Validation' : 'Held-out test';
      return split + ' layout ' + seed + ' · ' + names[fail.agent] + ', ' + system(fail.member) +
        '. The first error was at ' + fail.reason + '.';
    }
    return 'Both agents passed every test and validation episode. This replay compares their choices on the first test layout, seed ' + seed + '.';
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {initialEvent, hashFor, parseEvent, scores, selectionText};
  }
  if (typeof document === 'undefined') return;
  const data = root.PATCHWORK_SCALE;
  if (!data?.test?.policies || !data.replay?.agents) return;

  const el = key => document.getElementById(key);
  function make(tag, text) {
    const element = document.createElement(tag);
    if (text != null) element.textContent = text;
    return element;
  }
  function tableRows(id, values) {
    const body = el(id).tBodies[0];
    body.replaceChildren(...values.map(([label, ...cells]) => {
      const row = make('tr'), name = make('th', label);
      name.scope = 'row';
      row.append(name, ...cells.map(value => make('td', value)));
      return row;
    }));
  }
  function fields(list, items) {
    list.replaceChildren(...items.flatMap(([key, value]) => [make('dt', key), make('dd', value)]));
  }
  function showErrors() {
    const summary = data[el('scale-split').value].policies;
    const name = el('scale-stage').value;
    const buckets = policies.map(agent => summary[agent].by_stage_fanout[name]);
    const widths = [...new Set(buckets.flatMap(Object.keys))].sort((a, b) => a - b);
    tableRows('scale-errors', widths.map(width => [width, ...buckets.map(bucket => {
      const band = bucket[width];
      return band ? ratio(band.first_mistakes, band.reached) : '—';
    })]));
  }
  function showScore() {
    const summary = data[el('scale-split').value];
    el('scale-pairs').replaceChildren(...policies.map(agent => {
      const group = make('div'), score = summary.policies[agent];
      group.append(make('span', names[agent]), make('strong', ratio(score.both_repaired, score.layouts)), make('span', 'pairs repaired'));
      return group;
    }));
    tableRows('scale-scores', scores(summary));
    const h = summary.head_to_head;
    el('scale-matched').textContent = 'Both agents repaired ' + n(h.both) + ' pairs. Frozen alone repaired ' +
      n(h.frozen_only) + ', fresh alone ' + n(h.fresh_only) + ', and neither repaired ' + n(h.neither) + '.';
    const selected = splits[el('scale-split').value].toLowerCase();
    el('scale-width-note').textContent = 'Minimum and maximum choices seen on the correct path in the ' + selected + ' split.';
    el('scale-widths').replaceChildren(...data.config.levels.map(level => {
      const widths = policies.flatMap(agent => Object.entries(summary.policies[agent].by_stage_fanout[level])
        .filter(([, bucket]) => bucket.reached > 0).map(([width]) => Number(width)));
      const span = make('div'), lo = Math.min(...widths), hi = Math.max(...widths);
      const label = level === 'source' ? 'Retention rule' : level[0].toUpperCase() + level.slice(1);
      span.append(make('dt', label), make('dd', !widths.length ? '—' : lo === hi ? n(lo) : n(lo) + '–' + n(hi)));
      return span;
    }));
    showErrors();
  }
  function showStudy() {
    el('scale-stage').replaceChildren(...data.config.levels.map((name, i) => {
      const option = make('option', (i + 1) + ' · ' + name);
      option.value = name;
      return option;
    }));
    showScore();
    const inventory = Object.entries(splits).map(([key, label]) => [label, data.inventory[key]]);
    const count = inventory.reduce((sum, [, split]) => sum + split.endpoints, 0);
    const lo = Math.min(...inventory.map(([, split]) => split.min_endpoints));
    const hi = Math.max(...inventory.map(([, split]) => split.max_endpoints));
    el('scale-endpoints').textContent = n(count) + ' reachable endpoints across ' + n(data.config.layouts) + ' layouts, with ' +
      (lo === hi ? n(lo) : n(lo) + '–' + n(hi)) + ' endpoints per layout. An endpoint is a terminal consumer contract. The failing export is counted separately.';
    tableRows('scale-inventory', inventory.map(([label, split]) => [label, n(split.layouts), n(split.endpoints)]));
    el('scale-layout-bar').replaceChildren(...inventory.map(([, split]) => {
      const segment = make('i');
      segment.style.flexGrow = String(split.layouts);
      return segment;
    }));
    const pilot = data.pilot;
    el('scale-pilot').textContent = n(pilot.layouts) + ' layouts · ' + n(pilot.endpoints) + ' endpoints. The reference investigator repaired ' +
      n(pilot.reference_repairs) + ' of ' + n(pilot.episodes) + ' episodes. The grader rejected all ' + n(pilot.counterfactuals) + ' alternative patches.';
    el('scale-method').textContent = 'The frozen checkpoint comes from the original level-eight study (' +
      n(data.agents.frozen.training_episodes) + ' training episodes). An agent with the same policy architecture trained from scratch on ' +
      n(data.agents.fresh.training_episodes) + ' scaled training episodes. Both use policy seed ' + data.config.policy_seed +
      ' and have ' + data.config.budget + ' actions per test episode.';
    fields(el('scale-digests'), policies.map(agent => [names[agent] + ' SHA-256', data.agents[agent].checkpoint_sha256]));
    el('scale-replay-link').textContent = data.replay.first_failure ? 'Replay the first failure' : 'Replay the first test pair';
    el('replay-heading').textContent = data.replay.first_failure ? 'First failure replay' : 'Held-out pair replay';
    el('scale-selection').textContent = selectionText(data);
  }

  const replay = data.replay;
  let state = parseEvent(location.hash, replay), timer = null;
  const paths = new Map();
  function frames(agent, member) {
    const key = agent + member;
    if (!paths.has(key)) {
      const item = replay.agents[agent].members.find(run => run.member === member);
      paths.set(key, root.PairedReplay.frames(item));
    }
    return paths.get(key);
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    el('scale-play').textContent = state.index === 10 ? 'Replay' : 'Play';
  }
  function seek(change, updateUrl = true) {
    state = {...state, ...change};
    if (updateUrl) history.replaceState(null, '', hashFor(state));
    showEvent();
  }
  const map = root.RegistryMap.mount(el('scale-map'), (index, member) => {
    stop();
    seek(member === 'a' || member === 'b' ? {index, member} : {index});
  });
  function showEvent() {
    const {agent, member, index} = state;
    const pair = replay.agents[agent], events = frames(agent, member), event = events[index];
    const framePicker = el('scale-frame');
    el('scale-policy').value = agent;
    el('scale-member').value = member;
    if (framePicker.dataset.episode !== agent + member) {
      framePicker.replaceChildren(...events.map((entry, i) => {
        const option = make('option', entry.title);
        option.value = i;
        return option;
      }));
      framePicker.dataset.episode = agent + member;
    }
    framePicker.value = index;
    el('scale-permalink').href = hashFor(state);
    el('scale-back').disabled = index === 0;
    el('scale-next').disabled = index === events.length - 1;
    el('scale-play').textContent = timer !== null ? 'Pause' : index === events.length - 1 ? 'Replay' : 'Play';
    el('scale-position').textContent = 'Event ' + (index + 1) + ' of ' + events.length;
    map.update(pair, index);
    el('scale-event-title').textContent = system(member) + ' · ' + event.title;
    let note = event.text || '';
    if (event.kind === 'patch' && event.contract) note = root.ConsumerContract.explain(event.contract, system(member));
    if (event.kind === 'inspect') note = 'The agent opened ' + event.selected + ' from ' + n(event.choices.length) + ' candidates. ' + (event.text || '');
    el('scale-event-note').textContent = note;
    const rows = [...event.rows];
    if (event.kind === 'report') rows.push(['Reachable consumer endpoints', n(event.raw.data.consumer_endpoints)]);
    if (event.kind === 'verdict') {
      const grade = event.raw.data;
      rows.unshift(['Behavioral checks passed', ratio(grade.checks - grade.failures, grade.checks)]);
    }
    if (event.selector) rows.unshift([event.selectorLabel, event.selector]);
    fields(el('scale-evidence'), rows);
    const options = el('scale-options');
    options.hidden = !event.choices?.length;
    options.querySelector('ul').replaceChildren(...(event.choices || []).map(choice => {
      const row = make('li', choice.key + ' · ' + choice.component + (choice.chosen ? ' · Opened' : ''));
      if (choice.chosen) row.className = 'chosen-record';
      return row;
    }));
    el('scale-source').replaceChildren(...(event.code || []).map(([label, code]) => {
      const block = make('div'), pre = make('pre');
      pre.tabIndex = 0;
      pre.append(make('code', code));
      block.append(make('h4', label), pre);
      return block;
    }));
    el('scale-raw').textContent = JSON.stringify(event.raw, null, 2);
  }
  el('scale-split').addEventListener('change', showScore);
  el('scale-stage').addEventListener('change', showErrors);
  for (const [id, key] of [['scale-policy', 'agent'], ['scale-member', 'member'], ['scale-frame', 'index']]) {
    el(id).addEventListener('change', () => {
      stop();
      seek({[key]: key === 'index' ? Number(el(id).value) : el(id).value});
    });
  }
  for (const [id, direction] of [['scale-back', -1], ['scale-next', 1]]) {
    el(id).addEventListener('click', () => { stop(); seek({index: state.index + direction}); });
  }
  el('scale-play').addEventListener('click', () => {
    if (timer !== null) { stop(); return; }
    if (state.index === 10) seek({index: 0});
    timer = setInterval(() => {
      seek({index: state.index + 1});
      if (state.index === 10) stop();
    }, 1800);
    el('scale-play').textContent = 'Pause';
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  function openHash() {
    stop();
    if (location.hash.startsWith('#replay')) {
      seek(parseEvent(location.hash, replay), false);
      el('replay').scrollIntoView();
    }
  }
  window.addEventListener('hashchange', openHash);
  showStudy();
  el('scale-fallback').hidden = true;
  el('scale-results').hidden = el('replay').hidden = false;
  showEvent();
  if (location.hash.startsWith('#replay')) openHash();
})(typeof window === 'undefined' ? globalThis : window);
