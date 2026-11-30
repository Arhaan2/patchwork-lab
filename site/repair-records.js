/* Shared views of native repair observations and search records. */
(function (root) {
  'use strict';
  const reader = typeof module === 'object' && module.exports ? require('./locator-reader.js') : root.PatchworkLocatorReader;
  const {amount, node, num} = reader;

  function raw(frame, label, value) {
    if (value == null) return;
    const details = node('details');
    details.append(node('summary', label), node('pre', JSON.stringify(value, null, 2)));
    frame.append(details);
  }

  function fields(frame, rows, style = 'scale-fields') {
    const dl = node('dl', null, style);
    for (const [label, value] of rows) {
      if (value == null || value === '') continue;
      const group = node('div');
      group.append(node('dt', label), node('dd', value));
      dl.append(group);
    }
    if (dl.childElementCount) frame.append(dl);
  }

  function fixture(frame, record) {
    if (record?.expected == null || record.actual == null) return;
    const fixture = record.fixture;
    if (fixture?.input_unit && fixture.output_unit) frame.append(node('p', 'Convert a reading of ' + amount(fixture.reading, fixture.input_unit) + ' to whole ' + fixture.output_unit + 's.'));
    const output = value => fixture?.output_unit ? amount(value, fixture.output_unit) : num(value);
    fields(frame, [['Expected output', output(record.expected)], ['Observed output', output(record.actual)]], 'comparison');
  }

  function source(frame, label, text) {
    if (typeof text !== 'string' || !text) return;
    frame.append(node('h4', label), node('pre', text));
  }

  function renderCheck(frame, check) {
    const data = check.observation.data;
    frame.append(node('p', data.failed ? 'The tested group reproduced the failure.' : 'The tested group passed.'));
    const partition = node('div', null, 'partition');
    partition.setAttribute('aria-hidden', 'true');
    for (const [size, kept] of [[check.tested_count, data.failed], [check.before_count - check.tested_count, !data.failed]]) {
      const piece = node('span', null, kept ? 'retained' : '');
      piece.style.flexGrow = size;
      partition.append(piece);
    }
    frame.append(partition);
    fields(frame, [['Candidates before', num(check.before_count)], ['Exports tested', num(check.tested_count)],
      ['Candidates retained', num(check.retained_count)]]);
    raw(frame, 'Recorded group and result', check);
  }

  function inspection(frame, step) {
    const data = step.observation.data;
    if (data.summary) frame.append(node('p', data.summary));
    fields(frame, [['Action', step.action.type], ['Component', step.action.component], ['Record', data.kind],
      ['Followed selector', step.decision?.selector], ['Consumer', data.consumer], ['Consumer expectation', data.expected],
      ['Unit contract', data.contract?.input_unit ? data.contract.input_unit + ' → ' + data.contract.output_unit : null],
      ['Observed event', step.observation.event]]);
    source(frame, 'Source inspected', data.source);
    raw(frame, 'Action, evidence and observation', step);
  }

  const api = {raw, fields, fixture, source, renderCheck, inspection};
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PatchworkRepairRecords = api;
})(typeof window === 'undefined' ? globalThis : window);
