const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const site = path.join(__dirname, '..', 'site');
const read = name => readFileSync(path.join(site, name), 'utf8');

test('standalone studies identify EvalSim and retain their local lab navigation', () => {
  const studies = readdirSync(site).filter(name => name.endsWith('.html'));
  for (const name of studies) {
    const html = read(name);
    assert.match(html, /<title>[^<]*EvalSim Patchwork Lab[^<]*<\/title>/, name);
    assert.match(html, /href="evalsim-mark.svg"/, name);
    if (name === 'repair-preview.html') {
      assert.doesNotMatch(html, /class="lab-bar/);
      continue;
    }
    assert.match(html, /<a class="brand" href="https:\/\/arhaan2.github.io\/evalsim-site\/" aria-label="EvalSim home"><span class="mark" aria-hidden="true"><i><\/i><i><\/i><i><\/i><\/span>/, name);
    if (name !== 'index.html') {
      assert.match(html, /<a class="brand-lab"[^>]*href="(?:\.\/|(?:\.\/)?index\.html)">Patchwork Lab<\/a>/, name);
    }
  }
  const home = read('index.html');
  assert.match(home, /<h1 id="study-title"><span class="study-parent">EvalSim<\/span> Patchwork Lab<\/h1>/);
  assert.match(home, /data-player="repair-preview.html"/);
  assert.match(home, /class="repair-poster" src="repair-preview.webp"/);
  assert.match(home, /href="index.html\?view=replay&amp;event=1#episode"/);
});

function host(search = '', standalone = false) {
  const location = new URL('https://example.org/patchwork-lab/' + search);
  const frame = {
    contentWindow: {}, dataset: { player: 'repair-preview.html' },
    parentElement: { dataset: {} }, style: {}, removeAttribute() {}
  };
  const link = { href: new URL('index.html?view=replay&event=1#episode', location).href };
  const visual = { querySelector: selector => selector === 'iframe' ? frame : link };
  let deliver;
  const window = { addEventListener: (_type, callback) => { deliver = callback; } };
  if (standalone) window.top = window;
  const documentElement = {dataset: {}};
  vm.runInNewContext(read('repair-preview-host.js'), {
    URL, URLSearchParams, location,
    document: { documentElement, getElementById: () => visual }, window
  });
  return {frame, link, deliver, location, documentElement};
}

test('the embedded preview hands off the selected event only for its own valid messages', () => {
  const {frame, link, deliver, location} = host();
  assert.equal(frame.src, 'repair-preview.html');
  const update = {source: frame.contentWindow, origin: location.origin,
    data: {type: 'evalsim:patchwork-preview', event: 8, height: 375}};
  deliver({...update, source: {}});
  deliver({...update, origin: 'https://example.net'});
  deliver({...update, data: {...update.data, event: 13}});
  assert.equal(frame.parentElement.dataset.ready, undefined);
  assert.equal(new URL(link.href).searchParams.get('event'), '1');
  deliver(update);
  assert.equal(frame.parentElement.dataset.ready, '');
  assert.equal(frame.style.height, '375px');
  assert.equal(new URL(link.href).searchParams.get('event'), '8');
  assert.equal(new URL(link.href).hash, '#episode');
});

test('shared workbenches and replays keep the parent identity while embeds omit it', () => {
  for (const view of ['lab', 'replay']) {
    for (const standalone of [false, true]) {
      const {frame, deliver, documentElement} = host('?view=' + view, standalone);
      assert.equal(frame.src, undefined);
      assert.equal(deliver, undefined);
      assert.equal(documentElement.dataset.standaloneView, standalone ? view : undefined);
    }
  }
});
