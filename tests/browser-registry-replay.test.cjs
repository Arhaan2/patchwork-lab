const test = require("node:test");
const assert = require("node:assert/strict");
const {compare} = require("../site/revision-ui.js");

global.window = global;
require("../site/registry-data.js");
require("../site/paired-policy.js");
require("../site/registry-policy.js");

function checkHandlerFrames(pair) {
  const comparison = compare(pair);
  for (const [i, path] of comparison.paths.entries()) {
    const member = pair.members[i];
    const [config, registry, source] = [3, 5, 6].map(level => path[level]);
    const schema = config.raw.transition.observation.data.export_schema;
    const observed = registry.raw.transition.observation.data;
    const supported = observed.preferred_min <= schema && schema <= observed.preferred_max;
    const actual = observed.links.find(link => link.component === member.trace[5].action.component);
    assert.equal(path.length, 9);
    assert.equal(config.resolution, null);
    assert.equal(registry.resolution.configuration, config.selected);
    assert.equal(registry.resolution.schema, schema);
    assert.equal(registry.resolution.min, observed.preferred_min);
    assert.equal(registry.resolution.max, observed.preferred_max);
    assert.equal(registry.resolution.handler, supported ? "preferred" : "fallback");
    assert.equal(registry.resolution.chosen, undefined);
    assert.equal(source.resolution.handler, registry.resolution.handler);
    assert.equal(source.resolution.chosen, actual.key);
    assert.equal(source.selected, actual.component);
    assert.deepEqual(source.choices.filter(link => link.chosen).map(link => link.component), [actual.component]);
    if (!supported) assert.match(registry.resolution.reason, /below the minimum|exceeds the maximum/);
    assert.equal(path.at(-1).text, member.trace.at(-1).observation.data.passed ? "Repair verified" : "Repair rejected");
  }
  return comparison;
}

test("registry evidence is visible one read before the selected handler diverges", () => {
  const pair = PATCHWORK_REGISTRY.replay;
  const {paths, evidence, first} = checkHandlerFrames(pair);
  assert.equal(evidence, 5);
  assert.equal(first, 6);
  assert.equal(paths[0][evidence].selected, paths[1][evidence].selected);
  assert.deepEqual(new Set(paths.map(path => path[first].resolution.chosen)), new Set(["preferred", "fallback"]));
  for (const path of paths) assert.equal(path[first].resolution.chosen, path[first].resolution.handler);
});

test("visitor replay distinguishes what the registry permits from what the agent opened", () => {
  for (const count of [0, 16, 128]) {
    const model = RegistryStudy.create();
    RegistryStudy.train(model, count);
    const pair = RegistryStudy.replay(model);
    const {first} = checkHandlerFrames(pair);
    const firstSelection = pair.members[0].route.findIndex((value, i) => value !== pair.members[1].route[i]);
    assert.equal(first, firstSelection < 0 ? -1 : firstSelection + 1);
  }
});
