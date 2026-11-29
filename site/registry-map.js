/* Construct the route from the visible replay prefix. The two episodes can
   read different values from one record before their source selections split. */
(function (root) {
  'use strict';
  const registryStages = ['Report', 'Manifest', 'Revision', 'Config', 'Binding', 'Registry', 'Source', 'Repair', 'Verdict'];
  const profileStages = ['Report', 'Manifest', 'Revision', 'Config', 'Binding', 'Registry', 'Handler', 'Rule', 'Repair', 'Verdict'];
  const consumerStages = ['Report', 'Manifest', 'Revision', 'Config', 'Binding', 'Registry', 'Handler', 'Rule', 'Consumer', 'Patch', 'Verdict'];
  const systems = ['a', 'b'];
  const capitalize = word => word[0].toUpperCase() + word.slice(1);

  function observedStop(member, index, stages, lookup, contract) {
    if (index === 0) {
      const record = member.initial.data.component;
      return {identity: record, record, label: stages[index]};
    }
    if (index <= member.route.length) {
      const step = member.trace[index - 1];
      const record = step.action.component;
      if (index === 6) {
        const registry = member.trace[4].observation.data;
        const handler = registry.links.find(link => link.component === record).key;
        return {identity: record, record, label: capitalize(handler), handler};
      }
      if (index === 7 && lookup) {
        const key = lookup.chosen;
        const label = key === 'default' ? 'Default' : key === lookup.profile ? 'Profile rule' : key;
        return {identity: record, record, label, rule: key};
      }
      if (index === 8 && contract) {
        return {identity: record, record, label: contract.inherits ? 'Inheritor' : 'Override'};
      }
      return {identity: record, record, label: stages[index]};
    }
    const submission = member.trace.at(-1);
    if (index === stages.length - 2) {
      const {component, edit} = submission.action;
      if (contract) {
        const scope = contract.scope;
        return {identity: JSON.stringify([component, edit]), record: component, scope,
          label: scope === 'shared' ? 'Shared fix' : 'Local fix'};
      }
      return {identity: JSON.stringify([component, edit]), record: component, label: capitalize(edit)};
    }
    const passed = submission.observation.data.passed;
    return {identity: passed, label: passed ? 'Verified' : 'Rejected'};
  }

  function snapshot(pair, frame) {
    const stops = [];
    const depth = pair.members[0].route.length;
    const stages = depth === 8 ? consumerStages : depth === 7 ? profileStages : registryStages;
    const lookups = depth < 7 || frame < 6 ? [] : pair.members.map(member => {
      const opened = frame >= 7 ? member.trace[6].action.component : undefined;
      return root.ProfileLookup.read(member.trace[0].observation.data, member.trace[5].observation.data, opened);
    });
    const contracts = depth !== 8 || frame < 8 ? [] : pair.members.map(member =>
      root.ConsumerContract.read(member.initial.data, member.trace[6].observation.data,
        member.trace[7].observation.data, member.trace[3].observation.data,
        frame >= 9 ? member.trace[8].action : null));
    let split = false;
    stages.forEach((label, index) => {
      const reached = index <= frame;
      const values = reached ? pair.members.map((m, i) => observedStop(m, index, stages, lookups[i], contracts[i])) : [{label}, {label}];
      if (reached && values[0].identity !== values[1].identity) split = true;
      for (const [i, members] of (split ? systems : ['ab']).entries()) {
        stops.push({frame: index, stage: label, members, reached, ...values[i]});
      }
    });
    const ranges = frame < 5 ? [] : pair.members.map((member, i) => {
      const config = member.trace[2].observation.data;
      const registry = member.trace[4].observation.data;
      return {member: systems[i], schema: config.export_schema,
        min: registry.preferred_min, max: registry.preferred_max,
        handler: frame >= 6 ? observedStop(member, 6, stages).handler : null};
    });
    return {stops, ranges, lookups, contracts, stages};
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function station(stop, frame, onSeek, columns) {
    const node = element(onSeek ? 'button' : 'span', 'rm-station');
    const {members, reached, record, handler} = stop;
    const band = Math.floor(stop.frame / 3), cell = stop.frame % 3;
    const voice = members === 'ab' ? 'Systems A and B' : 'System ' + members.toUpperCase();
    const words = [voice, stop.stage];
    if (stop.label !== stop.stage) words.push(stop.label);
    if (record) words.push(record);
    if (!reached) words.push('later event');
    const name = words.join(', ');
    node.dataset.mapFrame = String(stop.frame);
    node.dataset.mapMembers = members;
    if (record) node.dataset.mapRecord = record;
    if (handler) node.dataset.mapHandler = handler;
    if (stop.rule) node.dataset.mapRule = stop.rule;
    if (stop.scope) node.dataset.mapScope = stop.scope;
    node.dataset.reached = String(reached);
    if (stop.frame === frame) node.setAttribute('aria-current', 'step');
    node.style.setProperty('--wide-column', stop.frame + 1);
    node.style.setProperty('--narrow-column', band % 2 ? 3 - cell : cell + 1);
    node.style.setProperty('--narrow-row', band * 2 + (members === 'b' ? 2 : 1));
    const half = Math.floor(stop.frame / columns), position = stop.frame % columns;
    node.style.setProperty('--medium-column', half % 2 ? columns - position : position + 1);
    node.style.setProperty('--medium-row', half * 2 + (members === 'b' ? 2 : 1));
    node.style.setProperty('--lane-span', members === 'ab' ? 2 : 1);
    if (onSeek) {
      node.type = 'button';
      node.title = name;
      node.setAttribute('aria-label', name);
      node.addEventListener('click', () => onSeek(stop.frame, stop.members));
    }
    const point = element('span', 'rm-point', members === 'ab' ? '' : members.toUpperCase());
    if (onSeek) point.setAttribute('aria-hidden', 'true');
    node.append(point, element('span', 'rm-label', stop.label));
    return node;
  }

  function compatibilityChart(rows) {
    const box = element('div', 'rm-ranges');
    const low = Math.min(...rows.flatMap(r => [r.min, r.schema]));
    const high = Math.max(...rows.flatMap(r => [r.max, r.schema]));
    // Leave a half-slot at either edge for an endpoint outside or on the interval.
    const position = value => (value - low + 0.5) * 100 / (high - low + 1) + '%';
    for (const r of rows) {
      const row = element('div', 'rm-range');
      row.dataset.rangeMember = r.member;
      row.dataset.schema = r.schema;
      row.dataset.min = r.min;
      row.dataset.max = r.max;
      if (r.handler) row.dataset.handler = r.handler;
      const eligible = r.min <= r.schema && r.schema <= r.max;
      const rangeLabel = 'v' + r.min + (r.min === r.max ? '' : '–v' + r.max);
      const track = element('span', 'rm-track');
      track.setAttribute('aria-hidden', 'true');
      track.style.setProperty('--start', position(r.min));
      track.style.setProperty('--end', position(r.max));
      track.style.setProperty('--schema', position(r.schema));
      track.append(element('span', 'rm-interval'), element('span', 'rm-pin'));
      const caption = element('span', 'rm-range-label', rangeLabel);
      const explanation = ', schema v' + r.schema + (eligible ? ' inside' : ' outside') + ' the preferred range';
      caption.append(element('span', 'sr-only', explanation));
      row.append(element('span', 'rm-system', 'System ' + r.member.toUpperCase()), track, caption);
      box.append(row);
    }
    const common = rows[0].schema === rows[1].schema;
    const key = element('div', 'rm-key');
    key.append(element('i', 'rm-key-range'), document.createTextNode('Preferred range'),
      element('i', 'rm-key-pin'), document.createTextNode(common ? 'Export v' + rows[0].schema : 'Export schema'));
    for (const symbol of key.children) symbol.setAttribute('aria-hidden', 'true');
    box.prepend(key);
    return box;
  }

  function evidenceTable(caption, labels, values, attribute) {
    const table = element('table', 'rm-profile');
    table.createCaption().textContent = caption;
    const head = table.createTHead().insertRow();
    for (const label of labels) {
      const th = element('th', '', label);
      th.scope = 'col';
      head.append(th);
    }
    const body = table.createTBody();
    for (const [i, cells] of values.entries()) {
      const row = body.insertRow();
      row.dataset[attribute] = systems[i];
      const name = element('th', '', 'System ' + systems[i].toUpperCase());
      name.scope = 'row';
      row.append(name);
      for (const [j, text] of cells.entries()) {
        const cell = row.insertCell();
        cell.dataset.heading = labels[j + 1];
        cell.textContent = text;
      }
    }
    return table;
  }

  function profileTable(lookups) {
    const same = lookups[0].profile === lookups[1].profile;
    const caption = same ? 'Lookup · ' + lookups[0].profile + '.retention' : 'Retention rule lookup';
    const labels = ['System', 'Fields for this profile'];
    if (lookups.every(item => item.chosen !== null)) labels.push('Rule opened');
    return evidenceTable(caption, labels, lookups.map(item => {
      const values = [item.fields.map(field => item.profile + '.' + field).join(', ') || 'None'];
      if (item.chosen !== null) values.push(root.ProfileLookup.describe(item.chosen, item.profile));
      return values;
    }), 'lookupMember');
  }

  function contractTable(contracts) {
    const oneRequest = contracts[0].request === contracts[1].request;
    const caption = 'Target requires ' + contracts[0].target + ' days' +
      (oneRequest ? ' · ' + contracts[0].request + '-day request' : '');
    const labels = ['System', 'Consumer contract'];
    if (contracts.every(item => item.scope !== null)) labels.push('Patch submitted');
    return evidenceTable(caption, labels, contracts.map(item => {
      const values = [(item.inherits ? 'Inherits' : 'Overrides') + ' · ' + item.expected + ' days' +
        (oneRequest ? '' : ' for ' + item.request + ' requested')];
      if (item.scope !== null) values.push(item.scope === 'shared' ? 'Shared fix' : 'Local override');
      return values;
    }), 'contractMember');
  }

  function drawLines(board, canvas) {
    const bounds = board.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 3);
    canvas.width = Math.ceil(bounds.width * ratio);
    canvas.height = Math.ceil(bounds.height * ratio);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.scale(ratio, ratio);
    ctx.lineCap = ctx.lineJoin = 'round';
    const colors = getComputedStyle(board), anchors = new Map();
    const foldColumns = Number(colors.getPropertyValue('--fold-columns'));
    for (const node of board.querySelectorAll('.rm-station')) {
      const {mapFrame, mapMembers, reached} = node.dataset;
      const p = node.firstElementChild.getBoundingClientRect();
      const anchor = {x: p.left + p.width / 2 - bounds.left, y: p.top + p.height / 2 - bounds.top};
      const step = Number(mapFrame);
      for (const member of mapMembers) anchors.set(step + member, anchor);
      if (!step) continue;
      const visited = reached === 'true';
      const color = !visited ? 'pending' : mapMembers;
      ctx.strokeStyle = colors.getPropertyValue('--rm-' + color).trim();
      ctx.lineWidth = visited ? 2.6 : 1.7;
      ctx.setLineDash(!visited ? [2, 5] : mapMembers === 'b' ? [4, 3] : []);
      const start = anchors.get((step - 1) + mapMembers[0]);
      ctx.beginPath();
      ctx.moveTo(start.x, start.y);
      if (foldColumns && step % foldColumns === 0) {
        // Turn around the edge of the folded route without crossing the station labels.
        const right = (step / foldColumns) % 2 === 1;
        const edge = right ? bounds.width - 5 : 5;
        const bend = right ? edge - 9 : edge + 9;
        ctx.lineTo(bend, start.y);
        ctx.quadraticCurveTo(edge, start.y, edge, start.y + 9);
        ctx.lineTo(edge, anchor.y - 9);
        ctx.quadraticCurveTo(edge, anchor.y, bend, anchor.y);
        ctx.lineTo(anchor.x, anchor.y);
      } else {
        const middle = (start.x + anchor.x) / 2;
        ctx.bezierCurveTo(middle, start.y, middle, anchor.y, anchor.x, anchor.y);
      }
      ctx.stroke();
    }
  }

  function mount(container, onSeek) {
    container.classList.add('registry-map');
    const board = element('div', 'rm-board');
    board.setAttribute('role', 'group');
    board.setAttribute('aria-label', 'Episode route');
    const canvas = element('canvas', 'rm-lines');
    canvas.setAttribute('aria-hidden', 'true');
    const footer = element('div', 'rm-detail');
    container.replaceChildren(board, footer);
    const observer = new ResizeObserver(() => drawLines(board, canvas));
    observer.observe(board);

    function update(pair, frame) {
      const {stops, ranges, lookups, contracts, stages} = snapshot(pair, frame);
      const foldedColumns = Math.ceil(stages.length / 2);
      board.style.setProperty('--map-fold-columns', foldedColumns);
      board.style.setProperty('--map-columns', stages.length);
      board.style.setProperty('--map-mobile-rows', Math.ceil(stages.length / 3) * 2);
      const focused = board.contains(document.activeElement) ? document.activeElement.dataset : null;
      board.replaceChildren(canvas, ...stops.map(s => station(s, frame, onSeek, foldedColumns)));
      footer.replaceChildren();
      if (contracts.length) footer.append(contractTable(contracts));
      else if (lookups.length) footer.append(profileTable(lookups));
      else if (ranges.length) footer.append(compatibilityChart(ranges));
      footer.hidden = !lookups.length && !ranges.length;
      drawLines(board, canvas);
      if (focused?.mapFrame !== undefined) {
        const buttons = board.querySelectorAll('[data-map-frame="' + focused.mapFrame + '"]');
        const restored = [...buttons].find(b => b.dataset.mapMembers === focused.mapMembers) || buttons[0];
        restored?.focus({preventScroll: true});
      }
    }
    return {update};
  }

  const api = {mount, snapshot};
  root.RegistryMap = api;
  if (typeof module !== 'undefined') module.exports = api;
})(typeof window === 'undefined' ? globalThis : window);
