/* Browse the native audit trail and compare the grader's manifests by record ID. */
(function (root) {
  'use strict';
  const common = typeof module === 'object' && module.exports;
  const reader = common ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = common ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, ratio, num, id, node} = reader;
  const roles = {target: 'Target export', inheriting: 'Inheriting consumer', isolated: 'Isolated consumer'};

  function manifestRows(check) {
    const allowed = new Set(check.expected), before = new Set(check.before), after = new Set(check.after);
    return check.records.map(record => ({
      id: record.id, tenant: record.tenant,
      authorized: allowed.has(record.id), before: before.has(record.id), after: after.has(record.id)
    }));
  }

  function eventsFor(replay, episode) {
    const events = [{key:'batch', label:'Batch audit'}];
    for (const [i, step] of replay.localization.entries()) {
      const selected = step.action.type === 'select_export';
      events.push({key:selected ? 'selection' : 'check/' + (i+1), label:selected ? 'Select export' : 'Group check ' + (i+1), step});
    }
    for (const [i, step] of episode.steps.entries()) {
      if (step.action.type === 'inspect') {
        events.push({key:'inspect/' + (i+1), label:'Inspect ' + (step.observation.data.kind || 'record').replaceAll('_',' '), step});
      } else {
        events.push({key:'patch', label:'Patch decision', step});
      }
    }
    for (const [i, check] of (episode.grade?.verifications || []).entries()) {
      events.push({key:'manifest/' + (i+1), label:roles[check.consumer] + ' · ' + check.batch, check});
    }
    return events;
  }

  function featuredEvent(events, episode) {
    const manifest = events.filter(e => e.check);
    const mismatch = manifest.find(e => JSON.stringify(e.check.after) !== JSON.stringify(e.check.expected));
    const target = manifest.find(e => e.check.consumer === 'target');
    if (!episode.passed) return mismatch || events.find(e => e.key === 'patch') || events.at(-1);
    return target || events.at(-1);
  }

  function scopeText(grade) {
    if (!grade?.scope) return '';
    const contract = grade.verifications?.find(v => v.consumer === 'inheriting');
    if (!contract) return 'Submitted scope · ' + grade.scope;
    const ownOnly = contract.allowed_tenants.every(t => t === contract.tenant);
    return (grade.scope === 'shared' ? 'Shared policy patch. ' : 'Local export patch. ') +
      (ownOnly ? 'The inheriting consumer also requires a tenant-only export.' :
        'The inheriting consumer has an explicit grant to export partner records.');
  }

  function drawManifest(frame, check, grade, replay) {
    frame.append(node('p',scopeText(grade),'scope-note'));
    const rows = manifestRows(check), section = node('div', null, 'manifest');
    const auth = rows.filter(r => r.authorized);
    section.append(node('p','Authorized tenants for this export · ' + check.allowed_tenants.join(', ')));
    const table = node('table'), head = table.createTHead().insertRow();
    table.createCaption().textContent = roles[check.consumer] + ' · ' + check.component;
    for (const title of ['Record','Owner','Grant','Before','After']) {
      const cell = node('th',title); cell.scope = 'col'; head.append(cell);
    }
    const body = table.createTBody();
    for (const r of rows) {
      const line = body.insertRow(), name = node('th',r.id);
      name.scope = 'row';
      line.append(name, node('td',r.tenant), node('td',r.authorized ? 'Allowed' : 'Outside grant'),
        node('td', r.before ? 'Returned' : 'Excluded', r.before && !r.authorized ? 'failed' : ''),
        node('td', r.after ? 'Returned' : 'Excluded', r.after !== r.authorized ? 'failed' : r.before && !r.after ? 'removed' : ''));
    }
    section.append(table, node('p',ratio(auth.filter(r => r.after).length, auth.length) + ' authorized records returned. ' +
      'Unauthorized records returned before and after · ' + rows.filter(r => !r.authorized && r.before).length +
      ' → ' + rows.filter(r => !r.authorized && r.after).length + '.'));
    frame.append(section);
    const links = node('nav',null,'manifest-links');
    links.setAttribute('aria-label','Compare this batch');
    const member = id('member').value, agent = id('agent').value;
    for (const [m, role, label] of [
      [member, check.consumer === 'target' ? 'inheriting' : 'target', check.consumer === 'target' ? 'Check the inheriting consumer' : 'Check the target export'],
      [member === 'a' ? 'b' : 'a', check.consumer, 'Compare the same export in system ' + (member === 'a' ? 'B' : 'A')]
    ]) {
      const index = replay.agents[agent][m].grade?.verifications.findIndex(v => v.batch === check.batch && v.consumer === role);
      if (index >= 0) {
        const link = node('a',label); link.href = '#replay/' + agent + '/' + m + '/manifest/' + (index+1); links.append(link);
      }
    }
    frame.append(links);
    records.raw(frame,'Recorded manifest check',check);
  }

  function render(frame, event, episode, replay) {
    frame.replaceChildren(node('h3',event.label));
    if (event.check) return drawManifest(frame,event.check,episode.grade,replay);
    if (event.key === 'batch') {
      frame.append(node('p',amount(replay.initial.data.exports.length,'synthetic export') + ' in the batch.'));
      if (replay.initial.data.clue) frame.append(node('p',replay.initial.data.clue.label));
      records.raw(frame,'Opening audit',replay.initial);
      return;
    }
    const step = event.step, data = step.observation.data;
    if (event.key.startsWith('inspect/')) {
      if (data.summary) frame.append(node('p',data.summary));
      const next = episode.steps[episode.steps.indexOf(step)+1]?.action;
      const followed = data.links?.find(link => next?.type === 'inspect' && link.component === next.component);
      records.fields(frame,[
        ['Inspected record',data.component], ['Unexpected records',data.unexpected_ids?.join(', ')],
        ['Catalog tenants',data.catalog_tenants?.join(', ')],
        ['Recorded owners',data.records?.map(r => r.id + ' · ' + r.tenant).join('\n')],
        ['Requesting tenant',data.contract?.tenant],
        ['Delegated tenants',data.contract && (data.contract.delegated_tenants.join(', ') || 'None')],
        ['Authorized records',data.expected?.join(', ')], ['Installed filter',data.policy],
        ['Shared binding',data.candidates?.shared], ['Local override',data.candidates?.local],
        ['Active reference',data.selector], ['Next record inspected',followed?.component],
        ['Inherited policy',followed?.effective_rule || data.effective_rule]
      ]);
      records.raw(frame,'Recorded inspection and links',step);
    } else if (event.key === 'patch') {
      frame.append(node('p',scopeText(data) || data.message || 'The agent submitted its patch.'));
      records.fields(frame,[['Binding',step.action.component],['Filter',step.action.edit],
        ['Cited contract',step.action.citation],['Verdict',episode.passed ? 'Verified' : 'Failed']]);
      records.raw(frame,'Submission and grade',step);
    } else {
      if (event.key === 'selection') {
        frame.append(node('p','Selected export · ' + step.action.component));
        if (data.summary) frame.append(node('p',data.summary));
        if (Array.isArray(data.actual)) records.fields(frame,[['Authorized',data.expected.join(', ')],['Returned',data.actual.join(', ')]]);
      } else if ('failed' in data) {
        frame.append(node('p',data.failed ? 'The group contains the export that failed its audit.' : 'Every export in this group passed its audit.'));
        records.fields(frame,[['Exports checked',data.checked],['Candidates retained',data.candidates?.length]]);
      }
      if (data.message) frame.append(node('p',data.message));
      records.raw(frame,'Recorded action and result',step);
    }
  }

  if (common) module.exports = {manifestRows, eventsFor, featuredEvent, scopeText};
  if (typeof document === 'undefined' || !root.PATCHWORK_TENANT) return;
  const {config, scores, replay} = root.PATCHWORK_TENANT;
  for (const [key,label] of Object.entries(agents)) {
    const col = node('th',label); col.scope = 'col'; id('score-head').append(col);
    id('agent').add(new Option(label,key));
  }
  for (const [label,format] of [
    ['Pairs repaired',s => ratio(s.pairs,scores.layouts)],
    ['Unauthorized rows before → after',s => num(s.foreign_before) + ' → ' + num(s.foreign_after)],
    ['Authorized rows retained',s => ratio(s.authorized_retained,s.authorized_expected)],
    ['Consumer regressions',s => num(s.consumer_regressions)]
  ]) {
    const row = node('tr'), heading = node('th',label);
    heading.scope = 'row';
    row.append(heading,...Object.keys(agents).map(key => node('td',format(scores.agents[key]))));
    id('rows').append(row);
  }
  id('cohort').textContent = amount(scores.layouts,'fresh layout pair') + '. One member needs a shared repair and the other a local override.';
  id('method').textContent = 'Both agents use their frozen investigation and scope policies. The same one-clue locator searches ' +
    amount(config.exports_per_layout,'export') + ' with up to ' + amount(config.group_budget,'group check') +
    '. Each agent then has ' + amount(config.repair_budget,'repair action') +
    ' to trace the audit and place the provided tenant-only filter. Record totals count each row in each graded export.';
  id('scores').hidden = false; id('fallback').hidden = true;
  if (location.protocol === 'file:') id('results-file').href = '../benchmarks/tenant-isolation-v1.json';
  if (!replay) return;
  const failed = replay.selection === 'first_failure';
  id('reason').textContent = 'Layout ' + replay.seed + ' · ' + (failed ? 'First held-out failure. ' + replay.reason : 'First verified pair. Both agents passed all held-out pairs.');
  let events, active, episode;
  function loadChoices(key, member, eventKey) {
    id('agent').value = key; id('member').value = member;
    episode = replay.agents[key][member]; events = eventsFor(replay,episode);
    const select = id('event'); select.replaceChildren();
    for (const event of events) select.add(new Option(event.label,event.key));
    active = events.find(e => e.key === eventKey) || featuredEvent(events,episode);
    draw();
  }
  function draw() {
    const i = events.indexOf(active);
    id('event').value = active.key;
    render(id('frame'),active,episode,replay);
    id('position').textContent = 'Event ' + (i+1) + ' of ' + events.length;
    id('prev').disabled = i === 0; id('next').disabled = i === events.length - 1;
    id('permalink').href = '#replay/' + id('agent').value + '/' + id('member').value + '/' + active.key;
  }
  function navigate() { history.replaceState(null,'',id('permalink').hash); }
  function seek(i) { active = events[i]; draw(); navigate(); }
  for (const name of ['agent','member']) id(name).addEventListener('change',() => {
    loadChoices(id('agent').value,id('member').value,active.key); navigate();
  });
  id('event').addEventListener('change',() => seek(id('event').selectedIndex));
  id('prev').addEventListener('click',() => seek(events.indexOf(active)-1));
  id('next').addEventListener('click',() => seek(events.indexOf(active)+1));
  function openHash() {
    const [section,agent,member,...event] = location.hash.split('/');
    if (section !== '#replay' && events) return;
    const key = Object.hasOwn(agents,agent) ? agent : replay.agent || 'frozen';
    loadChoices(key, member === 'a' || member === 'b' ? member : replay.member || 'a',event.join('/'));
    if (section === '#replay') id('replay').scrollIntoView();
  }
  window.addEventListener('hashchange',openHash);
  id('reader').hidden = id('permalink').hidden = false;
  openHash();
})(typeof window === 'undefined' ? globalThis : window);
