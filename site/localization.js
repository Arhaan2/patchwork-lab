/* The locator prefix is recorded once and shared by all four repair replays. */
(function (root) {
  'use strict';
  const names = {frozen: 'Frozen level eight', fresh: 'Freshly trained'};
  const policies = Object.keys(names);
  const n = value => Number(value).toLocaleString('en-US');
  const ratio = (value, total) => total === 0 ? '— (0 eligible)' : n(value) + ' / ' + n(total);
  const plural = (value, word) => n(value) + ' ' + word + (value === 1 ? '' : 's');
  const rangeLabel = ([start, stop]) => start + 1 === stop ? n(stop) : n(start + 1) + '–' + n(stop);
  const human = member => 'System ' + member.toUpperCase();
  const paired = typeof module !== 'undefined' && module.exports ? require('./revision-ui.js') : root.PairedReplay;

  function frames(replay, agent, member) {
    const prefix = replay.localization;
    const report = prefix.initial.data;
    const total = report.exports.length;
    const batchRange = [0, total];
    const items = [{
      kind: 'batch', title: 'Batch failure', raw: prefix.initial, rows: [
        ['Exports in batch', n(total)], ['Exports failing', n(report.failures)],
        ['Requested retention', report.requested_days + ' days'], ['Expected retention', report.expected + ' days'],
        ['Observed retention', report.actual + ' days']
      ], text: 'The opening report gives the batch result. The locator has yet to select an export.',
      before: batchRange, after: batchRange
    }];
    for (const [i, check] of prefix.checks.entries()) {
      const testedRange = [check.action.start, check.action.stop];
      const which = check.retained === 'tested' ? 'the tested group' : 'the other group';
      items.push({
        kind: 'group', title: 'Group check ' + (i + 1), raw: check,
        rows: [
          ['Candidates before', n(check.before)], ['Positions tested', rangeLabel(testedRange)],
          ['Group result', plural(check.failures, 'failure')], ['Kept for the next step', which],
          ['Positions retained', rangeLabel(check.after_range)]
        ], text: 'The check found ' + plural(check.failures, 'failure') + ' among ' +
          plural(check.tested, 'export') + '. The locator kept ' + which + '.',
        before: check.before_range, after: check.after_range, check
      });
    }
    const selected = prefix.selection;
    const lastRange = items.at(-1).after;
    items.push({
      kind: 'selection', title: prefix.located ? 'Export identified' : 'Export selection failed',
      rows: [
        ['Selected export', prefix.export], ['Group checks used', n(prefix.checks.length)],
        ['Expected retention', selected.observation.data.expected + ' days'],
        ['Observed retention', selected.observation.data.actual + ' days']
      ],
      text: prefix.located ? 'This export reproduced the batch failure. The repair agent can now inspect its records.'
        : 'The selected export did not reproduce the batch failure. The episode ended at selection.',
      raw: selected, before: lastRange, after: lastRange
    });
    if (prefix.located) {
      const run = replay.agents[agent].members.find(item => item.member === member);
      for (const [i, frame] of paired.frames(run).slice(1).entries()) {
        items.push({...frame, repairIndex: i + 1});
      }
    }
    return items;
  }

  function initialState(replay) {
    const fail = replay.first_failure;
    const selection = replay.localization.checks.length + 1;
    if (replay.phase === 'training') return {agent:'locator', member:'a', index:fail.check || selection};
    if (!fail) return {agent:'frozen', member:'a', index: Math.min(1, selection)};
    const index = fail.phase === 'localization' ? fail.check || selection :
      selection + (fail.reason === 'behavioral checks or citations' ? 10 : fail.level || 10);
    return {agent:fail.agent, member:fail.member, index};
  }
  function hashFor({agent, member, index}) {
    if (agent === 'locator') return '#training-failure/' + (index + 1);
    return '#replay/' + agent + '/' + member + '/' + (index + 1);
  }
  function parseEvent(hash, replay) {
    if (replay.phase === 'training') {
      const match = /^#training-failure\/(\d+)$/.exec(hash);
      const index = match ? Number(match[1]) - 1 : -1;
      return index >= 0 && index < replay.localization.checks.length + 2 ?
        {agent:'locator', member:'a', index} : initialState(replay);
    }
    const match = /^#replay\/(frozen|fresh)\/(a|b)\/(\d+)$/.exec(hash);
    if (match) {
      const index = Number(match[3]) - 1;
      if (index >= 0 && index < frames(replay, match[1], match[2]).length) {
        return {agent:match[1], member:match[2], index};
      }
    }
    return initialState(replay);
  }
  function scoreRows(scores) {
    const measures = [
      ['Repair after correct selection','repair_success_given_localized','localized_episodes'],
      ['End-to-end episodes repaired','end_to_end_repairs','episodes'],
      ['Both systems repaired','both_repaired',null],
      ['With the export supplied','known_export_repairs','episodes'],
      ['Healthy consumer regressions','sibling_regressions',undefined]
    ];
    return measures.map(([label, field, total]) => [label, ...policies.map(agent => {
      const summary = scores.policies[agent];
      if (total === undefined) return n(summary[field]);
      return ratio(summary[field], total === null ? scores.layouts : summary[total]);
    })]);
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {frames, initialState, hashFor, parseEvent, scoreRows};
  if (typeof document === 'undefined' || !root.PATCHWORK_LOCALIZATION) return;
  const data = root.PATCHWORK_LOCALIZATION;
  function selectedReplay(hash) {
    return data.training_replay && /^#training-failure(?:$|\/)/.test(hash) ? data.training_replay : data.replay;
  }
  let replay = selectedReplay(location.hash);
  const id = key => document.getElementById('loc-' + key);
  function make(tag, text) {
    const result = document.createElement(tag);
    if (text != null) result.textContent = text;
    return result;
  }
  function fields(element, rows) {
    element.replaceChildren(...rows.flatMap(([label, value]) => [make('dt', label), make('dd', value)]));
  }
  function showScores() {
    const {scores, config, locator} = data;
    id('scores').tBodies[0].replaceChildren(...scoreRows(scores).map(([label,...values]) => {
      const row = make('tr'), th = make('th',label);
      th.scope = 'row';
      row.append(th,...values.map(value=>make('td',value)));
      return row;
    }));
    id('hits').textContent = ratio(scores.located_layouts, scores.layouts);
    id('method').textContent = 'The known-export control gives each investigator the failing export directly. Each repair has its own ' + config.repair_budget + '-action budget.';
    id('hist').replaceChildren(...Object.entries(scores.group_checks_histogram).sort(([a],[b]) => a-b).map(([checks,count])=>{
      const row = make('div'), track = make('div'), mark=make('i');
      row.className='loc-hist-row';
      mark.style.width=100*count/scores.layouts+'%';
      track.setAttribute('aria-hidden','true');
      track.append(mark);
      row.append(make('span',plural(Number(checks),'check')),track,make('span',plural(count,'layout')));
      return row;
    }));
    id('training').textContent = 'The shared locator trained on ' + plural(locator.training.layouts,'separate layout') +
      ' and froze before this pilot. It could use up to ' + plural(config.group_budget,'group check') + ' per layout.';
    fields(id('fingerprints'), [['Locator',locator.checkpoint_sha256],...policies.map(agent=>[names[agent],data.agents[agent].checkpoint_sha256])]);
    id('open').textContent = data.replay.first_failure ? 'Replay the first failure' : 'Replay the first held-out pair';
    id('training-link').hidden = !data.training_replay;
  }
  function showSelection() {
    const training = replay.phase === 'training', fail = replay.first_failure;
    id('switch').hidden = !data.training_replay;
    id('switch').href = training ? '#replay' : '#training-failure';
    id('switch').textContent = training ? 'View held-out pair' : 'View training miss';
    id('agent').closest('label').hidden = id('member').closest('label').hidden = training;
    if (training) {
      id('replay-title').textContent = 'First locator training miss';
      id('selection').textContent = 'On training layout ' + replay.seed + ', this candidate locator discarded the group containing the failure and selected a healthy export. The run ended before repair.';
      return;
    }
    id('replay-title').textContent = fail ? 'First failure replay' : 'Held-out pair replay';
    id('selection').textContent = fail ? 'The first failed episode was layout ' + replay.seed + ', ' + names[fail.agent] + ', ' +
      human(fail.member) + '. It failed during ' + (fail.phase === 'localization' ? 'export selection' : 'repair') + '.'
      : 'Both agents repaired every held-out pair. This recording follows the first pair, layout ' + replay.seed + '.';
  }

  const cache = new Map();
  function getFrames(agent, member) {
    const key=agent+member;
    if (!cache.has(key)) cache.set(key,frames(replay,agent,member));
    return cache.get(key);
  }
  let state = parseEvent(location.hash,replay), timer=null;
  const map = root.RegistryMap.mount(id('map'), (frame, member) => {
    stop();
    const selection = replay.localization.checks.length + 1;
    seek({index:selection+frame, ...(['a','b'].includes(member)?{member}:{})});
  });
  function rangeBar(element, range, total) {
    element.style.left = (100*range[0]/total)+'%';
    element.style.width = (100*(range[1]-range[0])/total)+'%';
  }
  function searchView(event) {
    const total = replay.localization.initial.data.exports.length;
    const remaining = event.after[1]-event.after[0];
    id('figure-title').textContent = event.kind==='selection' ? event.title :
      plural(remaining, 'export') + (remaining === 1 ? ' remains' : ' remain');
    id('figure-note').textContent = event.kind==='batch' ? 'Positions in the original batch.' :
      'The dark band marks the retained positions in the original batch.';
    if (event.kind === 'group' && state.index === replay.first_failure?.check) {
      id('figure-note').textContent = 'The locator discarded the group containing the failing export at this check.';
    }
    rangeBar(id('before'),event.before,total);
    rangeBar(id('after'),event.after,total);
    id('last').textContent = 'Export '+n(total);
    const stats = event.kind==='group' ? [['Before',plural(event.check.before,'candidate')],['Tested',plural(event.check.tested,'export')],
      ['Result',plural(event.check.failures,'failure')],['Retained positions',rangeLabel(event.after)]] :
      event.kind==='selection' ? [['Chosen export',replay.localization.export],['Selection',replay.localization.located?'Correct':'Incorrect'],
        ['Checks used',n(replay.localization.checks.length)]] : [['Batch size',plural(total,'export')],['Reported failures',n(event.raw.data.failures)]];
    id('round').replaceChildren(...stats.map(([key,value])=>{
      const cell=make('div');cell.append(make('dt',key),make('dd',value));return cell;
    }));
  }
  function draw() {
    const {agent, member, index} = state;
    const items = getFrames(agent, member), event = items[index];
    const select = id('event');
    if (select.dataset.case !== agent + member) {
      select.replaceChildren(...items.map((frame, i) => {
        const option = make('option', frame.title);
        option.value = i;
        return option;
      }));
      select.dataset.case = agent + member;
    }
    select.value = index;
    id('agent').value = agent;
    id('member').value = member;
    id('permalink').href = hashFor(state);
    id('prev').disabled = index === 0;
    id('next').disabled = index === items.length - 1;
    id('position').textContent = 'Event ' + (index + 1) + ' of ' + items.length;
    id('play').textContent = timer !== null ? 'Pause' : index === items.length - 1 ? 'Replay' : 'Play';
    const repair = event.repairIndex != null;
    id('search').hidden = repair;
    id('map').hidden = !repair;
    if (repair) map.update(replay.agents[agent], event.repairIndex);
    else searchView(event);
    id('title').textContent = repair ? human(member) + ' · ' + event.title : event.title;
    let note = event.text || '';
    if (event.kind === 'inspect') {
      note = 'The investigator opened ' + event.selected + ' from ' + plural(event.choices.length, 'candidate') + '. ' + note;
    }
    if (event.kind === 'patch' && event.contract) note = root.ConsumerContract.explain(event.contract, human(member));
    id('note').textContent = note;
    fields(id('fields'), event.rows);
    id('code').replaceChildren(...(event.code || []).map(([label, code]) => {
      const section = make('div'), block = make('pre');
      block.tabIndex = 0;
      block.append(make('code', code));
      section.append(make('h4', label), block);
      return section;
    }));
    id('raw').textContent = JSON.stringify(event.raw, null, 2);
  }
  function seek(changes, update = true) {
    state = {...state, ...changes};
    state.index = Math.max(0, Math.min(state.index, getFrames(state.agent, state.member).length - 1));
    if (update) history.replaceState(null, '', hashFor(state));
    draw();
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    id('play').textContent = state.index === getFrames(state.agent, state.member).length - 1 ? 'Replay' : 'Play';
  }
  for (const [key,field] of [['agent','agent'],['member','member'],['event','index']]) {
    id(key).addEventListener('change', () => {
      stop();
      seek({[field]: field === 'index' ? Number(id(key).value) : id(key).value});
    });
  }
  for (const [key, step] of [['prev', -1], ['next', 1]]) {
    id(key).addEventListener('click', () => {
      stop();
      seek({index: state.index + step});
    });
  }
  id('play').addEventListener('click', () => {
    if (timer !== null) { stop(); return; }
    const last = getFrames(state.agent, state.member).length - 1;
    if (state.index === last) seek({index: 0});
    timer = setInterval(() => {
      seek({index: state.index + 1});
      if (state.index === last) stop();
    }, 1800);
    id('play').textContent = 'Pause';
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  function openHash() {
    stop();
    if (!location.hash.startsWith('#replay') && !location.hash.startsWith('#training-failure')) return;
    replay = selectedReplay(location.hash);
    showSelection();
    seek(parseEvent(location.hash, replay), false);
    document.getElementById('replay').scrollIntoView();
  }
  window.addEventListener('hashchange',openHash);
  showScores();
  showSelection();
  id('fallback').hidden=true;
  id('results').hidden=document.getElementById('replay').hidden=false;
  draw();
  if(location.hash.startsWith('#replay') || location.hash.startsWith('#training-failure')) openHash();
})(typeof window === 'undefined' ? globalThis : window);
