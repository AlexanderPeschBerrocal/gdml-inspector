// Exercise the real appearance model without WebGL. Browser tests cover the DOM
// controls, GPU uploads, rendered pixels and screenshots separately.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assets = process.argv[2];
vm.runInThisContext(fs.readFileSync(path.join(assets, 'appearance.js'), 'utf8'));
vm.runInThisContext(fs.readFileSync(path.join(assets, 'viewstate.js'), 'utf8'));

// Evaluate the actual capability/panel declarations in their source order.
// A read of a later const aborts lazy startup before any controls are created.
const lazy = fs.readFileSync(path.join(assets, 'lazy.html'), 'utf8');
const capability = lazy.match(/^const pickingSupported = .*;$/m);
const appearance = lazy.match(/^const appearance = buildAppearancePanel\([^]*?^}\);/m);
assert.ok(capability && appearance);
const startup = [capability, appearance].sort((a, b) => a.index - b.index).map(m => m[0]).join('\n');
for (const [manifest, supported] of [
  [{placements: {}, chunkFormat: 2}, true],
  [{placements: {}, chunkFormat: 3}, true],
  [{chunkFormat: 1}, false],
]) {
  let actual;
  vm.runInNewContext(startup, {
    MANIFEST: {...manifest, materialColors: {}},
    document: {getElementById() { return {}; }},
    buildAppearancePanel(root, options) { actual = options.supported; return {}; },
  });
  assert.equal(actual, supported);
}

global.Option = class { constructor(text, value) { this.text = text; this.value = value; } };
function panel(materials) {
  const controls = new Map();
  const root = {
    querySelector(id) {
      if (!controls.has(id)) controls.set(id, {
        value: '', checked: false, disabled: false,
        add(option) { if (!this.value) this.value = option.value; },
      });
      return controls.get(id);
    },
    querySelectorAll() { return [...controls.values()]; },
  };
  const model = buildAppearancePanel(root, {materials, onChange() {}});
  return {model, control: id => root.querySelector('#' + id)};
}
const materials = {Iron: [160, 165, 175, 225], Silicon: [80, 195, 120, 220]};
const {model, control} = panel(materials);
assert.deepEqual(model.rgba('Iron'), materials.Iron);
assert.equal(model.active(), false);
const initial = model.state();
const state = {
  palette: 'backend',
  materials: [{name: 'Iron', color: '#ff0011', opacity: .5}],
  placements: [{path: 'world/a', opacity: .25}],
};
assert.equal(validateAppearance(state), true);
assert.deepEqual(model.set(state, new Set(['world/a'])), []);
assert.deepEqual(model.rgba('Iron', null, 'world/a'), [255, 0, 17, 64]);
assert.deepEqual(model.rgba('Iron', null, 'world/b'), [255, 0, 17, 128]);
assert.deepEqual(model.rgba('Silicon'), materials.Silicon);
assert.equal(model.opacity('Iron', 'world/a'), .25);
assert.equal(model.opacity('Iron', 'world/b'), .5);
assert.equal(model.opacity('Silicon', 'world/b'), 1);
model.select('world/a');
assert.equal(control('placementOpacityOverride').checked, true);
model.select('world/b');
assert.equal(control('placementOpacityOverride').checked, false);
assert.deepEqual(model.state(), state); // changing selection retains the override
const roundTrip = panel(materials).model;
roundTrip.set(JSON.parse(JSON.stringify(model.state())), new Set(['world/a']));
assert.deepEqual(roundTrip.state(), state);
assert.deepEqual(roundTrip.rgba('Iron', null, 'world/a'), [255, 0, 17, 64]);
assert.deepEqual(materials.Iron, [160, 165, 175, 225]);
model.set(initial, new Set());
assert.deepEqual(model.rgba('Iron'), materials.Iron);
control('materialPalette').value = 'accessible'; control('materialPalette').onchange();
assert.notDeepEqual(model.rgba('Iron'), materials.Iron);
assert.equal(model.rgba('Iron')[3], 225); // palette preserves backend alpha
const reordered = panel({Silicon: materials.Silicon, Iron: materials.Iron}).model;
reordered.set(model.state(), new Set());
assert.deepEqual(reordered.rgba('Iron'), model.rgba('Iron'));
control('resetAppearance').onclick();
assert.deepEqual(model.state(), initial);
assert.deepEqual(model.set({palette: 'backend', materials: [{name: 'Gone', color: '#abcdef'}], placements: [{path: 'world/gone', opacity: .5}]}, new Set()), [
  {kind: 'appearance material', value: 'Gone'}, {kind: 'appearance placement', value: 'world/gone'},
]);

for (const mutate of [
  s => { s.palette = 'unknown'; },
  s => { s.materials[0].color = 'url(https://example.invalid)'; },
  s => { s.materials[0].color = ['#abcdef']; },
  s => { s.materials[0].opacity = NaN; },
  s => { s.materials[0].opacity = Infinity; },
  s => { s.placements[0].opacity = -1; },
  s => { s.placements[0].opacity = 2; },
  s => { s.materials.push({...s.materials[0]}); },
  s => { s.placements.push({...s.placements[0]}); },
]) {
  const bad = structuredClone(state); mutate(bad);
  assert.equal(validateAppearance(bad), false);
  const result = validateViewState({format: 'gdml-inspector-view', version: 1, viewer: 'standalone', appearance: bad}, []);
  assert.equal(result.ok, false);
  assert.ok(result.errors.some(e => e.includes('appearance')));
}
const envelope = {format: 'gdml-inspector-view', version: 1, viewer: 'standalone', appearance: state};
const checked = validateViewState(envelope, []);
assert.equal(checked.ok, true);
assert.deepEqual(checked.state.appearance, state);
assert.equal(validateViewState({...envelope, appearance: undefined}, []).ok, true); // older saved views
// Run the actual upload/binding functions with a recording GL object. This
// checks encoded object IDs and attribute divisors without a graphics driver.
function definition(file, name) {
  const source = fs.readFileSync(path.join(assets, file), 'utf8');
  const match = source.match(new RegExp(`function ${name}\\([^]*?\\n}`));
  assert.ok(match, `${name} definition exists`);
  return match[0];
}
const calls = [], uploaded = new Map();
let bound = null;
const gl = new Proxy({
  createBuffer() { return {}; },
  bindBuffer(target, buffer) { bound = buffer; },
  bufferData(target, data) { uploaded.set(bound, [...data]); },
  deleteBuffer(buffer) { uploaded.delete(buffer); },
}, {get(target, key) { return target[key] || ((...args) => calls.push([key, ...args])); }});
model.set(state, new Set(['world/a']));
const context = vm.createContext({
  gl, appearance: model,
  placements: {objects: [{material: 'Iron', path: 'world/a'}, {material: 'Iron', path: 'world/b'}]},
  hasTranslucentColors: colors => colors.some((v, i) => i % 4 === 3 && v < 255),
  bindBary() {},
  bindFeatureEdges() {},
  instExt: {
    vertexAttribDivisorANGLE: (...args) => calls.push(['divisor', ...args]),
    drawArraysInstancedANGLE: (...args) => calls.push(['draw', ...args]),
  },
});
vm.runInContext(definition('lazy.html', 'uploadAppearance'), context);
vm.runInContext(definition('lazy.html', 'drawInstancedChunk'), context);
const buffers = {kind: 'instanced', ids: new Uint32Array([1, 2]), gpuBytes: 500,
  pos: {}, mat: {}, id: {}, vis: {},
  meshes: [{first: 0, count: 36, instFirst: 0, instCount: 2, rgba: materials.Iron}]};
context.uploadAppearance(buffers);
assert.deepEqual(uploaded.get(buffers.color), [255, 0, 17, 64, 255, 0, 17, 128]);
assert.equal(buffers.gpuBytes, 508);
context.uploadAppearance(buffers);
assert.equal(buffers.gpuBytes, 508); // edits reuse the existing buffer
context.drawInstancedChunk(buffers, {pos: 0, m0: 1, m1: 2, m2: 3, color: 4, id: 5, vis: 6, bary: 7});
assert.ok(calls.some(c => c[0] === 'divisor' && c[1] === 4 && c[2] === 1));
assert.ok(calls.some(c => c[0] === 'divisor' && c[1] === 4 && c[2] === 0));
assert.ok(calls.some(c => c[0] === 'draw' && c[3] === 36 && c[4] === 2));
model.set(initial, new Set());
context.uploadAppearance(buffers);
assert.equal(buffers.color, null);
assert.equal(buffers.gpuBytes, 500);
assert.equal(uploaded.size, 0);
console.log('Appearance model, validation, colour uploads, instance binding and resource reset passed.');
