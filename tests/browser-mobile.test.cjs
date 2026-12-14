const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const site = path.join(__dirname, '..', 'site');
const read = name => readFileSync(path.join(site, name), 'utf8');

test('full studies enhance their links while the repair preview stays independent', () => {
  for (const page of readdirSync(site).filter(file => file.endsWith('.html'))) {
    const html = read(page);
    const scripts = html.match(/<script src="lab-menu.js" defer>/g) || [];
    assert.equal(scripts.length, page === 'repair-preview.html' ? 0 : 1, page);
    if (page === 'repair-preview.html') continue;
    assert.match(html, /<nav class="study-nav"[^>]*>.*class="all-labs"/, page);
    if (html.includes('study-tables.js')) {
      const deferred = [...html.matchAll(/<script src="([^"]+)" defer>/g)].map(match => match[1]);
      assert.equal(deferred.at(-1), 'study-tables.js', page);
    }
  }
});

function element() {
  const events = {};
  return {
    addEventListener(type, fn) { events[type] = fn; },
    emit(type, event) { events[type](event); },
    setAttribute(key, value) { this[key] = value; },
    getAttribute(key) { return this[key]; },
    contains(target) { return this === target; },
    append() {},
    focus() { this.focused = true; },
  };
}

function mount(embedded) {
  const nav = element(), compact = element(), document = element(), window = element();
  window.top = embedded ? {} : window;
  const bar = {querySelector: selector => selector === 'nav' ? nav : null};
  document.querySelector = () => bar;
  document.createElement = element;
  nav.before = button => { nav.button = button; };
  vm.runInNewContext(read('lab-menu.js'), {document, window, matchMedia: () => compact});
  return {nav, button: nav.button, document, compact};
}

test('the menu stays out of embeds and closes on selection, Escape, outside focus or desktop resize', () => {
  assert.equal(mount(true).button, undefined);
  const {nav, button, document, compact} = mount(false);
  assert.equal(button['aria-controls'], nav.id);
  assert.equal(button['aria-expanded'], 'false');
  for (const dismiss of [
    () => nav.emit('click', {target: {closest: () => true}}),
    () => document.emit('focusin', {target: {}}),
    () => document.emit('pointerdown', {target: {}}),
    () => compact.emit('change', {matches: false}),
    () => document.emit('keydown', {key: 'Escape'}),
  ]) {
    button.emit('click');
    assert.equal(button['aria-expanded'], 'true');
    dismiss();
    assert.equal(button['aria-expanded'], 'false');
  }
  assert.ok(button.focused);
});

test('mobile score labels come from the measured table and do not alter recorded values', () => {
  const labels = ['Measure', 'Halving', 'Fallback', 'Guided'];
  const cells = ['638', '636', '631'].map((textContent, i) => ({textContent, cellIndex: i + 1, dataset: {}}));
  const table = {
    tHead: {rows: [{cells: labels.map(textContent => ({textContent}))}]},
    querySelector: () => null,
    querySelectorAll: () => cells,
    classList: {add(name) { assert.equal(name, 'study-values'); }},
  };
  const document = {querySelectorAll: () => [table]};
  vm.runInNewContext(read('study-tables.js'), {document});
  assert.deepEqual(cells.map(c => c.dataset.column), labels.slice(1));
  assert.deepEqual(cells.map(c => c.textContent), ['638', '636', '631']);
});
