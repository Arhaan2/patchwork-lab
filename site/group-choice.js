/* Compare the measured actions at matching search rounds and repair stages. */
(function (root) {
  'use strict';
  const names = {trained: 'Trained locator', halving: 'Halving locator'};
  const sides = Object.keys(names);
  const agents = {frozen: 'Level-eight', fresh: 'Scale-trained'};
  const paired = typeof module !== 'undefined' && module.exports ? require('./revision-ui.js') : root.PairedReplay;
  const n = value => Number(value).toLocaleString('en-US');
  const fraction = (value, total) => n(value) + ' / ' + n(total);

  function timeline(replay, agent, member) {
    const routes = replay.locators;
    const repairs = Object.fromEntries(sides.map(side => {
      const route = routes[side];
      const run = route.agents[agent].members.find(item => item.member === member);
      return [side, route.located ? paired.frames(run).slice(1) : []];
    }));
    const events = [{kind:'batch', title:'Batch report'}];
    const rounds = Math.max(...sides.map(side => routes[side].checks.length));
    for (let i = 0; i < rounds; i++) {
      events.push({kind:'group', title:'Group check ' + (i + 1), round:i + 1,
        lanes:Object.fromEntries(sides.map(side => [side, routes[side].checks[i] || null]))});
    }
    events.push({kind:'selection', title:'Export selection'});
    const length = Math.max(...sides.map(side => repairs[side].length));
    for (let i = 0; i < length; i++) {
      const lanes = Object.fromEntries(sides.map(side => [side, repairs[side][i] || null]));
      const frame = lanes.trained || lanes.halving;
      events.push({kind:'repair', title:frame.title, lanes});
    }
    return events;
  }

  function initialState(replay) {
    const selection = 1 + Math.max(...sides.map(side => replay.locators[side].checks.length));
    const index = replay.selection === 'first_localization_failure' ? selection : replay.divergence?.check ?? 0;
    return {agent:'frozen', member:'a', index};
  }
  function hashFor({agent, member, index}, replay) {
    const base = replay?.selection === 'first_localization_failure' ? '#first-miss/' : '#replay/';
    return base + agent + '/' + member + '/' + (index + 1);
  }
  function parseEvent(hash, replay) {
    const match = /^#(?:replay|first-miss)\/(frozen|fresh)\/(a|b)\/(\d+)$/.exec(hash);
    if (match && hash.startsWith(hashFor(initialState(replay),replay).split('/')[0] + '/')) {
      const index = Number(match[3]) - 1;
      if (index >= 0 && index < timeline(replay, match[1], match[2]).length) {
        return {agent:match[1], member:match[2], index};
      }
    }
    return initialState(replay);
  }

  function exportColors(exports, check) {
    const tested = new Set(check.tested), retained = new Set(check.retained);
    return exports.map(id => retained.has(id) ? (tested.has(id) ? 1 : 2) : (tested.has(id) ? 3 : 0));
  }

  function scoreRows(scores) {
    const locators = sides.map(side => scores.locators[side]);
    const rows = [
      ['Exports found', ...locators.map(s => fraction(s.located, s.layouts))],
      ['Group checks, all layouts', ...locators.map(s => n(s.checks))],
      ['Selections with multiple candidates left', ...locators.map(s => n(s.unresolved_selections))]
    ];
    for (const [agent, label] of Object.entries(agents)) {
      rows.push([label + ' pairs repaired', ...locators.map(s => fraction(s.repairs[agent].pairs, s.layouts))]);
    }
    return rows;
  }

  function explainLane(route, event, side) {
    const report = route.initial.data;
    if (event.kind === 'batch') return [
      'Review the failed batch.', n(report.exports.length) + ' exports enter the search.',
      'The export retained ' + report.actual + ' days against a requirement of ' + report.expected + '.',
    ];
    if (event.kind === 'group') {
      const check = event.lanes[side];
      if (!check) return ['Wait for export selection.', n(route.remaining.length) + ' candidates remain.',
        'Search finished after ' + n(route.checks.length) + ' group checks.'];
      return [check.label, n(check.before.length) + ' → ' + n(check.retained.length) + ' candidates.',
        n(check.tested.length) + ' exports tested. ' + (check.observation.data.failed ? 'The group contains the failure.' : 'The group passed.')];
    }
    if (event.kind === 'selection') {
      const selected = route.selection.observation.data;
      return ['Select ' + route.export + '.', route.located ? 'The repair episode opens.' : 'The search ends before repair.',
        'Observed ' + selected.actual + ' days. Required ' + selected.expected + ' days.'];
    }
    const frame = event.lanes[side];
    if (!frame) return ['Search ended at export selection.', 'No repair was submitted.', 'The selected export was healthy.'];
    if (frame.kind === 'inspect') {
      const choice = frame.choices.find(option => option.chosen);
      return ['Open ' + frame.selected + '.', frame.text,
        choice ? 'The preceding record links to ' + choice.component + '.' : 'The selected record has no matching outgoing link in the preceding observation.'];
    }
    if (frame.kind === 'patch') {
      const action = frame.raw.action;
      const info = Object.fromEntries(frame.rows);
      return [info['Source edit'] + ' on ' + action.component + '.', 'Edit submitted to the ' + info['Repair owner'].toLowerCase() + '.',
        n(action.evidence.length) + ' records cited. The grader verdict is pending.'];
    }
    const verdict = frame.raw.data;
    return ['Evaluate the submitted repair.', frame.text, n(verdict.checks) + ' behavioral checks. ' + n(verdict.sibling_regressions) + ' consumer regressions.'];
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {timeline, initialState, hashFor, parseEvent, exportColors, scoreRows, explainLane};
  }
  if (typeof document === 'undefined' || !root.PATCHWORK_GROUP_CHOICE) return;
  const data = root.PATCHWORK_GROUP_CHOICE;
  function selectedReplay(hash) {
    return hash.startsWith('#first-miss') && data.failure_replay ? data.failure_replay : data.replay;
  }
  let replay = selectedReplay(location.hash);
  const id = key => document.getElementById('gc-' + key);
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  };
  function fields(list) {
    const dl = make('dl');
    for (const [label, value] of list) dl.append(make('dt', label), make('dd', value));
    return dl;
  }
  function table(body, rows) {
    for (const [label, ...values] of rows) {
      const row = make('tr'), head = make('th', label);
      head.scope = 'row';
      row.append(head, ...values.map(value => make('td', value)));
      body.append(row);
    }
  }
  function describeClue(clue) {
    return clue.label;
  }
  function optionText(options) {
    return options.map(o => o.label + ' (' + n(o.count) + ')').join(' · ');
  }

  function drawMatrix(panel, exports, check) {
    const canvas = make('canvas');
    const columns = 50, pitch = 4;
    canvas.width = columns * pitch - 1;
    canvas.height = Math.ceil(exports.length / columns) * pitch - 1;
    canvas.setAttribute('role','img');
    canvas.setAttribute('aria-label', n(check.tested.length) + ' exports tested, ' + n(check.retained.length) + ' retained. Each square represents one export in manifest order.');
    const ctx = canvas.getContext('2d');
    if (ctx) {
      const palette = ['#d4ded7','#155744','#649dd0','#ab7f50'];
      for (const [i, color] of exportColors(exports, check).entries()) {
        ctx.fillStyle = palette[color];
        ctx.fillRect(i % columns * pitch, Math.floor(i / columns) * pitch, pitch - 1, pitch - 1);
      }
    }
    panel.append(canvas);
  }

  function showRepair(panel, frame) {
    const evidence = make('details');
    evidence.append(make('summary', 'Inspect ' + frame.title.toLowerCase()), fields(frame.rows));
    panel.append(evidence);
    if (frame.code?.length) {
      const source = make('details');
      source.append(make('summary','Policy source'));
      for (const [label, code] of frame.code) source.append(make('p', label), make('pre', code));
      panel.append(source);
    }
  }
  function showLane(side, event, split) {
    const route = replay.locators[side];
    const report = route.initial.data;
    const panel = make('section');
    panel.className = 'gc-lane';
    const decision = make('dl');
    decision.className = 'episode-decision';
    decision.append(...root.PatchworkDecision.rows(explainLane(route, event, side)));
    panel.append(make('h4', names[side]), decision);
    if (event.kind === 'group') {
      const check = event.lanes[side];
      if (check) {
        drawMatrix(panel, report.exports, check);
        if (side === 'trained') {
          const ranking = make('details');
          ranking.append(make('summary','Why choose this group?'),
            make('p','Estimated checks plus a ' + n(data.config.miss_cost) + '-check penalty weighted by the chance of a miss. Lower scores rank first.'));
          ranking.append(fields(check.options.map(option => {
            const estimate = check.estimates[option.group];
            return [option.label, (estimate.loss_numerator / estimate.mass).toFixed(2)];
          })));
          panel.append(ranking);
        } else if (!split) {
          const options = make('details');
          options.append(make('summary','Available groups'), make('p', optionText(check.options)));
          panel.append(options);
        }
      }
    } else if (event.kind === 'repair' && event.lanes[side]) {
      showRepair(panel, event.lanes[side]);
    }
    return panel;
  }
  let state = parseEvent(location.hash, replay);
  let timer = null;
  const cache = new Map();
  function currentEvents() {
    const key = replay.selection + '/' + state.agent + '/' + state.member;
    if (!cache.has(key)) cache.set(key, timeline(replay, state.agent, state.member));
    return cache.get(key);
  }
  function draw() {
    const events = currentEvents();
    state.index = Math.min(Math.max(0,state.index),events.length - 1);
    const event = events[state.index];
    const split = event.kind === 'group' && event.round === replay.divergence?.check;
    id('title').textContent = split ? 'First divergence · check ' + event.round : event.title;
    const clue = replay.locators.trained.initial.data.clue;
    id('context').textContent = split ? describeClue(clue) + ' Both could check any of these groups. ' + optionText(replay.divergence.options) + '.'
      : event.kind === 'group' || event.kind === 'batch' ? describeClue(clue)
      : event.kind === 'selection' ? 'Each locator commits to one export. A correct selection opens the repair episode.'
      : agents[state.agent] + ' investigator · System ' + state.member.toUpperCase();
    id('lanes').replaceChildren(...sides.map(side => showLane(side, event, split)));
    id('legend').hidden = event.kind !== 'group';
    id('agent').value = state.agent;
    id('member').value = state.member;
    id('event').replaceChildren(...events.map((entry,i) => {
      const option = make('option',entry.title + (entry.kind === 'group' && entry.round === replay.divergence?.check ? ' · first divergence' : ''));
      option.value = String(i);
      return option;
    }));
    id('event').value = String(state.index);
    id('position').textContent = n(state.index + 1) + ' / ' + n(events.length);
    id('prev').disabled = state.index === 0;
    id('next').disabled = state.index === events.length - 1;
    id('permalink').href = hashFor(state,replay);
    id('jump').hidden = !replay.divergence;
    if (replay.divergence) id('jump').href = hashFor({...state,index:replay.divergence.check},replay);
    const raw = Object.fromEntries(sides.map(side => {
      const route = replay.locators[side];
      return [side,event.kind === 'batch' ? route.initial : event.kind === 'selection' ? route.selection :
        event.kind === 'repair' ? event.lanes[side]?.raw ?? null : event.lanes[side]];
    }));
    id('raw').textContent = JSON.stringify(raw,null,2);
  }
  function seek(changes, update = true) {
    state = {...state,...changes};
    draw();
    if (update) history.replaceState(null,'',hashFor(state,replay));
  }
  function stop() {
    if (timer !== null) clearInterval(timer);
    timer = null;
    id('play').textContent = 'Play';
  }
  for (const key of ['agent','member','event']) {
    id(key).addEventListener('change', () => {
      stop();
      seek(key === 'event' ? {index:Number(id(key).value)} : {[key]: id(key).value});
    });
  }
  id('prev').addEventListener('click', () => { stop(); seek({index:state.index - 1}); });
  id('next').addEventListener('click', () => { stop(); seek({index:state.index + 1}); });
  id('play').addEventListener('click', () => {
    if (timer !== null) return stop();
    if (state.index === currentEvents().length - 1) seek({index:0});
    id('play').textContent = 'Pause';
    timer = setInterval(() => {
      seek({index:state.index + 1});
      if (state.index === currentEvents().length - 1) stop();
    }, 1800);
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  function openHash() {
    stop();
    if (!location.hash.startsWith('#replay') && !location.hash.startsWith('#first-miss')) return;
    replay = selectedReplay(location.hash);
    state = parseEvent(location.hash,replay);
    showSelection();
    draw();
    document.getElementById('replay').scrollIntoView();
  }
  window.addEventListener('hashchange',openHash);
  function showStudy() {
    const scores = data.scores;
    for (const side of sides) {
      const s = scores.locators[side], pair = make('div');
      pair.append(make('dt',names[side] + ' · mean checks'), make('dd',(s.checks/s.layouts).toFixed(2)));
      id('cost').append(pair);
    }
    table(id('scores').tBodies[0],scoreRows(scores));
    table(id('repairs').tBodies[0], Object.entries(agents).flatMap(([agent,label]) => [
      [label + ' repairs after location', ...sides.map(side => {
        const run = scores.locators[side].repairs[agent];
        return fraction(run.verified,run.started);
      })],
      [label + ' consumer regressions', ...sides.map(side => n(scores.locators[side].repairs[agent].regressions))]
    ]));
    const cost = scores.cost_comparison;
    id('paired').textContent = 'The trained locator used fewer checks on ' + n(cost.fewer) + ' layouts, the same number on ' + n(cost.equal) + ', and more on ' + n(cost.more) + '.';
    id('open').textContent = data.replay.divergence ? 'Replay the first divergence' : 'Replay the first held-out pair';
    id('miss').hidden = !data.failure_replay;
    const outcomes = {relevant:'Inside named group', incidental:'Outside named group', neutral:'No change cited'};
    table(id('clues').tBodies[0], Object.entries(outcomes).map(([key,label]) => {
      const item = scores.clue_outcomes[key];
      return [label, n(item.layouts), ...sides.map(side => item.layouts ?
        (item.locators[side].checks / item.layouts).toFixed(2) : '—')];
    }));
    const groups = data.locator.groups;
    id('training').textContent = 'On ' + n(data.config.train_layouts) + ' separate training layouts, a revision clue named a failing group on ' +
      n(groups.revision.hits) + ' of ' + n(groups.revision.batches) + ' reports, and a schedule clue on ' + n(groups.schedule.hits) + ' of ' +
      n(groups.schedule.batches) + '. The fitted locator uses those frequencies to rank the legal groups at each check. Both repair checkpoints stayed frozen.';
    const blind = scores.clue_blind;
    id('ablated').textContent = 'With the clue masked, the same choice rule used ' + n(blind.checks) + ' checks across ' + n(blind.layouts) +
      ' held-out layouts and found ' + n(blind.located) + ' failing exports.';
    const fingerprints = [['Locator',data.locator.checkpoint_sha256], ...Object.entries(agents).map(([agent,name]) => [name,data.agents[agent].checkpoint_sha256])];
    id('hashes').replaceChildren(...fields(fingerprints).children);
  }
  function showSelection() {
    const missed = replay.selection === 'first_localization_failure';
    id('selection').textContent = missed ?
      'Layout ' + replay.seed + ' is the first held-out locator miss. Compare the final candidates and selections, or step back through the checks.'
      : replay.divergence ? 'Layout ' + replay.seed + ' is the first held-out pair where the locators tested different exports.'
      : 'The recorded locators made the same group choices on every held-out layout. This is the first test pair.';
    id('switch').hidden = !data.failure_replay;
    id('switch').href = missed ? '#replay' : '#first-miss';
    id('switch').textContent = missed ? 'Replay the first divergence' : 'Replay the first missed export';
  }
  showStudy();
  showSelection();
  id('results').hidden = document.getElementById('replay').hidden = false;
  id('fallback').hidden = true;
  draw();
  if (location.hash.startsWith('#replay') || location.hash.startsWith('#first-miss')) openHash();
})(typeof window === 'undefined' ? globalThis : window);
