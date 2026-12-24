// Calculations of the viewers that need no browser: eta lines, framing, picking
// limits, screenshot annotations and the comparison overlay.
const assert = require('assert/strict');
const fs = require('fs');
const path = require('path');

const files = ['clipping.js', 'camera.js', 'eta.js', 'picking.js', 'screenshot.js', 'overlay.js'];
const source = files.map(f => fs.readFileSync(path.join(process.argv[2], f), 'utf8')).join('\n');
const names = ['etaTransverse', 'placeEtaLabels', 'fitBox', 'createPicker', 'annotateScreenshot', 'buildOverlay', 'overlayPath'];
const v = new Function(`${source}; return {${names.join(',')}};`)();
const near = (actual, expected, what) => {
  assert.equal(actual.length, expected.length, what);
  actual.forEach((x, i) => assert.ok(Math.abs(x - expected[i]) < 1e-6, `${what}: ${actual} instead of ${expected}`));
};

// A matrix from its rows, stored by columns as WebGL wants it.
const matrix = rows => [0, 1, 2, 3].flatMap(c => rows.map(row => row[c]));
// All entries differ, so that no two of them can be mixed up unnoticed.
const rows = [[2, 0.5, 0.25, 4], [0.75, 3, 1.25, -6], [0.1, 0.2, 0.9, 1], [0.3, 0.4, 1, 10]];
const mvp = matrix(rows);
// Where a point is drawn, as fractions of the width and height.
const project = point => {
  const [x, y, , w] = rows.map(r => r[0] * point[0] + r[1] * point[1] + r[2] * point[2] + r[3]);
  return [(1 + x / w) / 2, (1 - y / w) / 2];
};

// --- eta.js: the plane of the lines -------------------------------------------
// The direction more across the beam counts, not the one with the larger scale.
near(v.etaTransverse(matrix([[6, 0, 8, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]])), [0, 1], 'screen up');
near(v.etaTransverse(matrix([[1, 0, 0, 0], [0, 6, 8, 0], [0, 0, 0, 0], [0, 0, 0, 1]])), [1, 0], 'screen right');
near(v.etaTransverse(matrix([[3, 4, 0, 0], [0, 0, 1, 0], [0, 0, 0, 0], [0, 0, 0, 1]])), [0.6, 0.8], 'oblique');

// --- eta.js: labels ------------------------------------------------------------
global.document = {createElement: () => ({style: {}})};
const container = {children: [], appendChild(el) { this.children.push(el); }};
const canvas = {clientWidth: 400, clientHeight: 200};
const labels = [{text: 'front', point: [1, 3, 2]}, {text: 'behind', point: [0, 0, -20]}];
v.placeEtaLabels(container, labels, mvp, canvas, true);
assert.equal(container.children[0].style.display, 'block');
near([container.children[0].style.left, container.children[0].style.top].map(parseFloat), (([x, y]) => [400 * x, 200 * y])(project([1, 3, 2])), 'label');
assert.equal(container.children[1].style.display, 'none', 'a label behind the camera');
v.placeEtaLabels(container, [], mvp, canvas, true);
assert.equal(container.children[0].style.display, 'none', 'a label no longer used');

// --- camera.js: fitting --------------------------------------------------------
const fit = v.fitBox([10, 20, 30, 12, 26, 39], 1);
near(fit.centre, [11, 23, 34.5], 'centre');
near([fit.dist], [1.6 * 11], 'distance');
near([v.fitBox([0, 0, 0, 1, 0, 0], 5).dist, v.fitBox([1, 1, 1, 1, 1, 1], 5).dist], [5, 20], 'smallest distances');

// --- picking.js: clicks outside the canvas -------------------------------------
let reads = [];
const gl = new Proxy({}, {get(_, name) {
  if (/^[A-Z0-9_]+$/.test(name)) return name;
  if (name === 'checkFramebufferStatus') return () => 'FRAMEBUFFER_COMPLETE';
  if (name === 'readPixels') return (x, y, w, h, format, type, pixel) => { reads.push([x, y]); pixel.set([4, 1, 0, 0]); };
  if (/^getAttribLocation$/.test(name)) return () => 0;
  return () => ({});
}});
const picker = v.createPicker(gl);
const click = (x, y) => picker.pick(x, y, {width: 8, height: 5, view: {mvp, origin: [0, 0, 0]}, clip: null, draw() {}});
for (const [x, y] of [[0, 0], [7, 4]]) assert.equal(click(x, y), 4 + 256 - 1);
assert.deepEqual(reads, [[0, 0], [7, 4]]);
for (const [x, y] of [[-1, 0], [0, -1], [8, 0], [0, 5]]) assert.equal(click(x, y), -1);
assert.equal(reads.length, 2, 'nothing is read outside the canvas');

// --- overlay.js ------------------------------------------------------------------
const side = (sha256, size, diagnostics, provenance = true) => ({
  scene: {
    meta: {
      sourceFile: `${sha256}.gdml`, world: 'w', objects: 1, vertices: 3, triangles: 1, bbox: [0, 0, 0, size, 1, 1],
      materials: {Fe: size}, materialColors: {Fe: [size, 0, 0, 255], [sha256]: [1, 1, 1, 255]}, solidTypes: {box: 1},
      semanticVolumeCounts: {}, warnings: [`warning ${sha256}`], diagnostics,
      ...(provenance ? {provenance: {tool: {version: sha256}, input: {file: `${sha256}.gdml`, sha256}}} : {}),
    },
    positions: new Float32Array(9), colors: new Uint8Array(12), ids: new Uint32Array(3),
    objects: [{id: 0, path: 'w/x', solid: 's', firstVertex: 0}],
  },
  hierarchy: [], solids: {s: {type: 'box', params: {x: size}}, t: {type: 'box', params: {x: 1}}},
});
const problem = identifier => ({identifier, message: `problem in ${identifier}`, severity: 'warning'});
const overlay = v.buildOverlay(
  side('aa', 2, [problem('s')]), side('bb', 3, [problem('s'), problem('t')]), {a: 'A.gdml', b: 'B.gdml'});
const meta = overlay.scene.meta;
// "s" differs between the files, so B's gets a new name wherever it is used.
assert.deepEqual(overlay.scene.objects.map(o => o.solid), ['s', 's [B]']);
assert.deepEqual(meta.diagnostics.map(d => [d.identifier, d.message]),
  [['s', 'A: problem in s'], ['s [B]', 'B: problem in s'], ['t', 'B: problem in t']]);
assert.deepEqual(meta.warnings, ['A: warning aa', 'B: warning bb']);
assert.deepEqual(meta.provenance, {
  tool: {version: 'aa'},
  input: {file: 'A.gdml + B.gdml', sha256: 'aa+bb'},
  inputs: {A: {file: 'aa.gdml', sha256: 'aa'}, B: {file: 'bb.gdml', sha256: 'bb'}},
});
assert.deepEqual({...meta.materials}, {Fe: 5});
assert.deepEqual(meta.materialColors, {Fe: [2, 0, 0, 255], aa: [1, 1, 1, 255], bb: [1, 1, 1, 255]});
assert.deepEqual(meta.bbox, [0, 0, 0, 3, 1, 1]);
const old = v.buildOverlay(side('aa', 2, [], false), side('bb', 3, []), {a: 'A', b: 'B'});
assert.equal(old.scene.meta.provenance, undefined, 'an old export without provenance');

// --- screenshot.js: annotations ----------------------------------------------------
// Text is ten pixels wide per character; every rectangle and text is recorded.
function context() {
  const calls = {text: [], rects: [], panels: []};
  let corners = [];
  return {
    calls, textAlign: 'left',
    measureText: text => ({width: 10 * text.length}),
    fillText(text, x, y) { calls.text.push([text, x, y, this.textAlign, this.fillStyle]); },
    fillRect(...r) { calls.rects.push(r); },
    beginPath() { corners = []; },
    arcTo(x1, y1, x2, y2) { corners.push([x1, y1], [x2, y2]); },
    fill() {
      const xs = corners.map(c => c[0]), ys = corners.map(c => c[1]);
      calls.panels.push([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
    },
    moveTo() {}, closePath() {}, strokeText() {}, strokeRect() {},
  };
}
const camera = {dist: 1000, projection: 'orthographic'};
const W = 800, H = 1100; // a font of 20 pixels, with a padding of 14
async function annotate(options, hooks = {}, materials = []) {
  const ctx = context();
  const drawn = await v.annotateScreenshot(
    ctx, W, H, {axes: () => [], mvp: () => mvp, info: () => [], camera: () => camera, ...hooks}, options, false, materials);
  return {...ctx.calls, drawn};
}
const inside = ([x0, y0, x1, y1], x, y, width) => assert.ok(
  x >= x0 && x + width <= x1 && y >= y0 && y + 20 <= y1 + 1e-9, `text at ${[x, y, width]} leaves its panel ${[x0, y0, x1, y1]}`);

(async () => {
  const axes = () => [{text: 'X', point: [1, 3, 2], color: 'red'}, {text: 'Y', point: [0, 0, -20], color: 'green'}];
  const points = await annotate({axes: true}, {axes, labels: () => [{text: 'η=0', point: [-2, 2, 0], color: 'violet'}]});
  const at = point => (([x, y]) => [W * x - 20 / 3, H * y - 10])(project(point));
  near(points.text[0].slice(1, 3), at([1, 3, 2]), 'axis label');
  near(points.text[1].slice(1, 3), at([-2, 2, 0]), 'eta label');
  assert.deepEqual(points.text.map(t => [t[0], t[4]]), [['X', 'red'], ['η=0', 'violet']], 'not the one behind the camera');
  assert.deepEqual((await annotate({axes: false}, {axes})).text, []);

  const lines = ['short', 'the longest line', 'middle one'];
  const caption = await annotate({caption: true}, {info: () => lines});
  assert.deepEqual(caption.text.map(t => t[0]), lines);
  near(caption.panels[0], [14, 14, 14 + 160 + 28, 14 + 3 * 27 + 28 - 7], 'caption panel');
  for (const [text, x, y] of caption.text) inside(caption.panels[0], x, y, 10 * text.length);

  const materials = Array.from({length: 16}, (_, i) => ({name: `material ${i}`, color: `c${i}`}));
  const legend = await annotate({legend: true}, {}, materials);
  assert.deepEqual(legend.text.map(t => t[0]), [...materials.slice(0, 14).map(m => m.name), '+ 2 more']);
  assert.equal(legend.rects.length, 14, 'one swatch per listed material');
  assert.equal(legend.panels[0][3], H - 14);
  for (const [text, x, y] of legend.text) inside(legend.panels[0], x, y, 10 * text.length);
  legend.rects.forEach(([x, y, w], i) => {
    assert.equal(y, legend.text[i][2], 'a swatch is beside its name');
    assert.ok(x + w < legend.text[i][1]);
  });
  assert.equal(legend.drawn.legend.length, 16);
  assert.equal((await annotate({legend: true}, {}, materials.slice(0, 14))).text.length, 14);

  const scale = await annotate({scaleBar: true});
  const {px, label} = scale.drawn.scaleBar;
  const [bar, left, right] = scale.rects;
  assert.equal(bar[2], px);
  near([left[0], right[0] + right[2]], [bar[0], bar[0] + px], 'end marks at the ends of the bar');
  const [text, x, y, align] = scale.text[0];
  assert.deepEqual([text, align], [label, 'right']);
  near([x], [bar[0] + px], 'the label ends with the bar');
  inside(scale.panels[0], x - 10 * label.length, y, 10 * label.length);
  assert.ok(bar[0] >= scale.panels[0][0] + 14 - 1e-9, 'the panel has a margin around the bar');
  near([scale.panels[0][2], scale.panels[0][3]], [W - 14, H - 14], 'scale bar panel');
})().catch(error => { console.error(error); process.exit(1); });
