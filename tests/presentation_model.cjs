const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const assets = process.argv[2];
vm.runInThisContext(fs.readFileSync(path.join(assets, 'presentation.js'), 'utf8'));
vm.runInThisContext(fs.readFileSync(path.join(assets, 'viewstate.js'), 'utf8'));

assert.deepEqual(presentationRgb('#123456'), [18 / 255, 52 / 255, 86 / 255]);
const theme = {mode: 'theme', color: '#ffffff'};
assert.deepEqual(presentationColors(theme, false).background, [.985, .99, 1]);
assert.deepEqual(presentationColors(theme, true).background, [.027, .067, .122]);
assert.deepEqual(presentationColors(theme, false).highlight, [1, .82, .2, .5]);
for (let r = 0; r <= 255; r += 17) for (let g = 0; g <= 255; g += 17) for (let b = 0; b <= 255; b += 17) {
  const background = [r, g, b].map(v => v / 255);
  const foreground = presentationInk(background);
  const light = presentationLuminance(background), ink = presentationLuminance(foreground);
  assert.ok((Math.max(light, ink) + .05) / (Math.min(light, ink) + .05) >= 4.5);
}
const custom = {mode: 'custom', color: '#808080'};
assert.deepEqual(presentationColors(custom, false), presentationColors(custom, true));
assert.deepEqual(presentationColors(custom, true, [0, 0, 0]).wire, [1, 1, 1, 1]);
assert.deepEqual(presentationColors(custom, true, [1, 1, 1]).highlight, [0, 0, 0, 1]);
assert.deepEqual(custom, {mode: 'custom', color: '#808080'});

const controls = new Map();
const root = {querySelector(id) { if (!controls.has(id)) controls.set(id, {}); return controls.get(id); }};
let changes = 0, dark = false;
const model = buildPresentationPanel(root, {dark: () => dark, onChange() { changes++; }});
assert.equal(changes, 0); // initialization must not call into an uninitialized renderer
assert.deepEqual(model.state(), theme);
model.set(custom); dark = true;
assert.deepEqual(model.colors().background, presentationRgb(custom.color));
controls.get('#resetBackground').onclick();
assert.deepEqual(model.state(), theme);
assert.equal(changes, 1);

const envelope = {format: 'gdml-inspector-view', version: 1, viewer: 'standalone', display: {background: custom}};
assert.deepEqual(validateViewState(envelope, []).state.display.background, custom);
for (const background of [null, [], {mode: 'custom', color: 'red'}, {mode: 'url', color: '#ffffff'}, {mode: 'theme', color: ['#ffffff']}]) {
  assert.equal(validateBackground(background), false);
  assert.equal(validateViewState({...envelope, display: {background}}, []).ok, false);
}
assert.equal(validateViewState({...envelope, display: {theme: 'light'}}, []).ok, true);
assert.equal(validateViewState({...envelope, display: {wireframeMode: 'feature'}}, []).ok, true);
assert.equal(validateViewState({...envelope, display: {wireframeMode: 'all'}}, []).ok, true);
assert.equal(validateViewState({...envelope, display: {wireframeMode: 'diagonals'}}, []).ok, false);
const original = {
  palette: 'accessible', materials: [{name: 'Iron', color: '#123456', opacity: .1}],
  placements: [{path: 'world/a', opacity: .2}],
};
for (const [name, expected] of [
  ['opaque', {opacity: 100, wireframe: false, fill: true, oit: false}],
  ['translucent', {opacity: 45, wireframe: false, fill: true, oit: true}],
  ['wireframe', {opacity: 100, wireframe: true, fill: false, oit: false}],
]) {
  const {appearance, ...display} = presentationPresetState(name, original, ['Silicon', 'Iron']);
  assert.deepEqual(display, expected);
  assert.deepEqual(appearance, {palette: 'accessible', materials: [
    {name: 'Iron', color: '#123456', opacity: 1}, {name: 'Silicon', opacity: 1},
  ], placements: []});
  const saved = validateViewState({...envelope, display: {...display, preset: name}}, []);
  assert.equal(saved.ok, true);
  assert.deepEqual(saved.state.display, {...display, preset: name});
}
assert.equal(original.materials[0].opacity, .1);
assert.equal(original.placements[0].opacity, .2);
for (const display of [{fill: 'yes'}, {oit: 'yes'}, {preset: 'unknown'}]) {
  assert.equal(validateViewState({...envelope, display}, []).ok, false);
}

async function checkPresetControls() {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const model = buildPresentationPanel(root, {
    dark: () => false, onChange() {},
    async onPreset(name, current) { await pending; return current(); },
  });
  controls.get('#presentationPreset').value = 'opaque';
  const applying = controls.get('#presentationPreset').onchange();
  model.customize(); release(); await applying;
  assert.equal(model.preset(), 'custom'); // a pending preset cannot overwrite a later edit
  controls.get('#presentationPreset').value = 'wireframe';
  await controls.get('#presentationPreset').onchange();
  assert.equal(model.preset(), 'wireframe');
  model.setFill(false);
  assert.equal(model.fill(), false);
  controls.get('#fillSurfaces').checked = true;
  controls.get('#fillSurfaces').onchange();
  assert.equal(model.preset(), 'custom');
  assert.equal(model.fill(), true);
  let calls = 0;
  buildPresentationPanel(root, {dark: () => false, onChange() {}, onPreset() { calls++; }, canWireframe: false});
  controls.get('#presentationPreset').value = 'wireframe';
  await controls.get('#presentationPreset').onchange();
  assert.equal(calls, 0);
}
checkPresetControls().then(() => console.log('Backgrounds, contrast, presets, cancellation and saved-state validation passed.')).catch(error => { console.error(error); process.exitCode = 1; });
