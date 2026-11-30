/* Show both patch methods against the same recorded export permissions. */
(function (root) {
  'use strict';
  const common = typeof module === 'object' && module.exports;
  const reader = common ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const records = common ? require('./repair-records.js') : root.PatchworkRepairRecords;
  const {agents, amount, ratio, num, id, node} = reader;
  const members = ['a','b'], arms = ['supplied','written'];
  const roles = {target:'Target export', inheriting:'Inheriting consumer', isolated:'Isolated consumer'};

  function checkFor(episode, consumer, batch) {
    return episode.grade?.verifications.find(v => v.consumer === consumer && v.batch === batch);
  }

  function outcome(check, recordId) {
    if (!check) return null;
    return check.after.includes(recordId);
  }

  function grantRows(replay, pair) {
    const w = replay.witness;
    if (!w) return [];
    return [w.granted_member,w.ungranted_member].map(member => {
      const supplied = checkFor(pair[member].supplied,'target',w.batch);
      const written = checkFor(pair[member].written,'target',w.batch);
      const check = supplied || written;
      return {member, grant:check ? check.grants.includes(w.partner) : null,
        expected:check ? check.expected.includes(w.record) : null,
        supplied:outcome(supplied,w.record), written:outcome(written,w.record)};
    });
  }

  function eventsFor(replay, pair) {
    const events = [{hash:'#replay/batch',label:'Opening audit',kind:'batch'}];
    replay.localization.forEach((step,i) => events.push({hash:'#replay/check/'+(i+1),label:'Group check '+(i+1),kind:'check',step}));
    if (replay.selections?.a || replay.selections?.b) events.push({hash:'#replay/export',label:'Selected export',kind:'selection'});
    if (replay.phase === 'localization') return events;
    const inspections = episode => episode.steps.filter(s => s.action.type === 'inspect');
    const longest = members.flatMap(m => arms.map(a => inspections(pair[m][a]))).sort((a,b) => b.length-a.length)[0];
    longest.forEach((step,i) => events.push({hash:'#replay/inspect/'+(i+1),label:'Inspect '+(step.observation.data.kind || 'record').replaceAll('_',' '),kind:'inspect',i}));
    events.push({hash:'#replay/patch',label:'Submitted filters',kind:'patch'});
    if (replay.witness) events.push({hash:'#replay/grants',label:'One partner record, two permissions',kind:'grants'});
    const seen = new Set();
    for (const m of members) for (const a of arms) {
      for (const check of pair[m][a].grade?.verifications || []) {
        const key = '#replay/'+check.consumer+'/'+encodeURIComponent(check.batch);
        if (seen.has(key)) continue;
        seen.add(key);
        events.push({hash:key,label:roles[check.consumer]+' · '+check.batch,kind:'manifest',consumer:check.consumer,batch:check.batch});
      }
    }
    return events;
  }

  function tableWith(header, label, className) {
    const table = node('table',null,className);
    table.setAttribute('aria-label',label);
    const row = table.createTHead().insertRow();
    for (const name of header) { const th = node('th',name); th.scope='col'; row.append(th); }
    table.createTBody();
    return table;
  }

  function returns(value) { return value == null ? 'Ungraded' : value ? 'Returned' : 'Excluded'; }

  function addOutcome(table, name, expected, supplied, written) {
    const tr = table.tBodies[0].insertRow(), th = node('th',name); th.scope='row'; tr.append(th);
    for (const [label,value] of [['Expected',expected],['Supplied filter',supplied],['Written filter',written]]) {
      const style = label === 'Expected' || value == null ? '' : expected === value ? 'match' : 'mismatch';
      const td = node('td',returns(value),style); td.dataset.label=label; tr.append(td);
    }
  }

  function showSource(frame, pair) {
    const grid = node('div',null,'record-grid'); frame.append(grid);
    for (const arm of arms) {
      const sources = new Map(), column = node('div');
      grid.append(column);
      for (const m of members) {
        const episode=pair[m][arm];
        const step=episode.steps.findLast(s => s.action.type === 'submit');
        const src=arm === 'written' ? step?.action.source : episode.grade?.source_after;
        if (typeof src === 'string') sources.set(src,[...(sources.get(src) || []),m.toUpperCase()]);
      }
      for (const [src,systems] of sources) {
        const label=(arm === 'written' ? 'Filter written by the agent' : 'Supplied filter') +
          (systems.length===2 ? '' : ' · System '+systems[0]);
        const pre=node('pre',null,'predicate'); pre.append(node('code',src)); column.append(node('h4',label),pre);
      }
    }
  }

  function render(frame,event,replay,pair) {
    if (event.kind === 'grants') {
      const {witness:w} = replay;
      frame.append(node('p','Record '+w.record+' belongs to partner '+w.partner+'. Both filters were tested on this row in the target export.'));
      const table = tableWith(['Target permission','Expected','Supplied filter','Written filter'],'Partner record by grant','outcomes');
      for (const r of grantRows(replay,pair)) {
        const permission = r.grant == null ? 'Grant unrecorded' : r.grant ? 'Grant present' : 'No grant';
        addOutcome(table,'System '+r.member.toUpperCase()+' · '+permission,r.expected,r.supplied,r.written);
      }
      frame.append(table);
      showSource(frame,pair);
      const link = node('a','See every target record in this batch');
      link.href='#replay/target/'+encodeURIComponent(w.batch); frame.append(link);
      return;
    }
    if (event.kind === 'batch') {
      frame.append(node('p',amount(replay.initial.data.exports.length,'synthetic export')+' in the audit.'));
      if (replay.initial.data.clue) frame.append(node('p',replay.initial.data.clue.label));
      records.raw(frame,'Opening audit record',replay.initial); return;
    }
    if (event.kind === 'check') {
      const data=event.step.observation.data;
      if ('failed' in data) frame.append(node('p',data.failed ? 'The group contains a failing export.' : 'All exports in the group passed.'));
      records.fields(frame,[['Exports checked',data.checked],['Candidates remaining',data.candidates?.length]]);
      records.raw(frame,'Recorded group check',event.step); return;
    }
    if (event.kind === 'patch') showSource(frame,pair);
    const grid = node('div',null,'record-grid'); frame.append(grid);
    for (const m of members) {
      const panel = node('div'); grid.append(panel); panel.append(node('h4','System '+m.toUpperCase()));
      if (event.kind === 'manifest') {
        const s = checkFor(pair[m].supplied,event.consumer,event.batch), w = checkFor(pair[m].written,event.consumer,event.batch);
        const check = w || s;
        if (!check) { panel.append(node('p','No graded export for this batch.')); continue; }
        panel.append(node('p','Authorized tenants · '+check.allowed_tenants.join(', ')));
        const table = tableWith(['Record','Expected','Supplied filter','Written filter'],roles[event.consumer]+' records for system '+m.toUpperCase(),'outcomes');
        for (const r of check.records) {
          const role = r.tenant === check.tenant ? 'requester' : r.tenant === check.partner ? 'partner' : 'other';
          addOutcome(table,r.id+' · '+role,check.expected.includes(r.id),outcome(s,r.id),outcome(w,r.id));
        }
        if (check.records.length) panel.append(table); else panel.append(node('p','This batch contains no records.'));
        records.raw(panel,'Recorded before and after manifests',{supplied:s,written:w});
      } else if (event.kind === 'patch') {
        for (const [arm,label] of [['supplied','Supplied'],['written','Written']]) {
          const ep = pair[m][arm], step = ep.steps.findLast(s => s.action.type === 'submit');
          panel.append(node('p',label+' filter · '+(ep.passed ? 'Verified' : 'Failed')));
          records.fields(panel,[['Scope',ep.grade?.scope],['Binding',step?.action.component],['Citation',step?.action.citation],['Filter error',ep.grade?.source_error]]);
          records.raw(panel,'Recorded '+arm+' submission',step);
        }
      } else {
        const s = event.kind === 'selection' ? replay.selections[m] :
          [pair[m].written,pair[m].supplied].map(ep => ep.steps.filter(s=>s.action.type==='inspect')[event.i]).find(Boolean);
        if (!s) { panel.append(node('p','No recorded action.')); continue; }
        const d = s.observation.data;
        if (d.summary) panel.append(node('p',d.summary));
        records.fields(panel,[['Record',d.component],['Active reference',d.selector],['Tenant',d.contract?.tenant],
          ['Partner grants',d.contract?.delegated_tenants?.join(', ') || (d.contract?.delegated_tenants ? 'None' : '')],
          ['Authorized records',d.expected?.join(', ')],['Returned records',d.actual?.join(', ')]]);
        records.raw(panel,'Native action and observation',s);
      }
    }
  }

  if (common) module.exports = {checkFor,grantRows,eventsFor};
  if (typeof document === 'undefined' || !root.PATCHWORK_FILTER_WRITING) return;
  const {config,scores,replay} = root.PATCHWORK_FILTER_WRITING;
  for (const [key,label] of Object.entries(agents)) {
    const table = tableWith(['Measure','Supplied','Written'],label+' filter comparison');
    table.createCaption().textContent=label+' agent';
    for (const [name,format] of [
      ['Pairs repaired',s=>ratio(s.pairs,scores.layouts)],
      ['Granted partner rows kept',s=>ratio(s.target.partner_kept,s.target.partner_granted)],
      ['Partner rows excluded without a grant',s=>ratio(s.target.partner_excluded,s.target.partner_ungranted)],
      ['Requester rows kept',s=>ratio(s.target.own_kept,s.target.own_total)],
      ['Unrelated rows excluded',s=>ratio(s.target.unrelated_excluded,s.target.unrelated_total)],
      ['Healthy consumer regressions',s=>num(s.consumer_regressions)]
    ]) {
      const r=table.tBodies[0].insertRow(), h=node('th',name); h.scope='row'; r.append(h);
      for (const a of arms) r.append(node('td',format(scores.agents[key][a])));
    }
    id('tables').append(table); id('agent').add(new Option(label,key));
  }
  id('cohort').textContent=amount(scores.layouts,'fresh layout pair')+'. A pair passes when both exports and their downstream consumers match their authorized record lists.';
  id('method').textContent='Each agent trained its filter writer on separate layouts. Its existing investigation and scope choices stayed frozen. Both methods used the same audit, patch binding and grader, with up to '+
    amount(config.group_budget,'group check')+' and '+amount(config.repair_budget,'repair action')+'. The supplied filter keeps the requester’s own rows. Partner counts in these tables cover the patched target export.';
  id('scores').hidden=false; id('fallback').hidden=true;
  if (location.protocol === 'file:') id('results-file').href = '../benchmarks/filter-writing-v1.json';
  if (!replay) return;
  const url=new URL(location.href), requested=url.searchParams.get('agent');
  const key=Object.hasOwn(agents,requested) ? requested : replay.agent || 'frozen';
  id('agent').value=key;
  id('agent').addEventListener('change',() => {
    const dest=new URL(location.href); dest.searchParams.set('agent',id('agent').value);
    dest.hash=id('permalink').hash; location.assign(dest);
  });
  id('reason').textContent='Layout '+replay.seed+' · '+(replay.selection === 'first_failure'
    ? 'First failure · '+[agents[replay.agent],replay.member?.toUpperCase(),replay.arm,replay.reason].filter(Boolean).join(' · ')
    : 'First verified pair.');
  const pair=replay.agents[key], events=eventsFor(replay,pair);
  id('grants-link').hidden=!replay.witness;
  const focus=replay.witness ? '#replay/grants' : events.at(-1).hash;
  reader.startReplay(events,focus,'paired result',(frame,event)=>render(frame,event,replay,pair));
})(typeof window === 'undefined' ? globalThis : window);
