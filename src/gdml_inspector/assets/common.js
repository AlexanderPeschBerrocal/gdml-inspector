// Small helpers shared by both viewers (injected at build time, like
// clipping.js): schema compatibility checking, chunk digest verification and
// messages for missing or lost WebGL.

const SUPPORTED_SCHEMA_VERSION = 2;

// Schema 1 is everything exported before input/chunk digests were recorded
// (it carries no schemaVersion at all). Anything newer than this viewer reads
// is refused with guidance rather than half-working.
function schemaStatus(declared) {
  const version = declared === undefined ? 1 : declared;
  if (!Number.isInteger(version) || version < 1 || version > SUPPORTED_SCHEMA_VERSION) {
    return {
      level: 'future',
      message: `This file declares schema ${JSON.stringify(declared)}, which this viewer (schema ${SUPPORTED_SCHEMA_VERSION}) cannot read. It was probably exported by a newer gdml-inspector: update gdml-inspector, or re-export it with this version.`,
    };
  }
  if (version < SUPPORTED_SCHEMA_VERSION) {
    return {
      level: 'old',
      message: `This file uses schema ${version} (exported before input and chunk digests were recorded). It still displays, but its provenance cannot be verified: re-export it with a current gdml-inspector.`,
    };
  }
  return {level: 'ok', message: ''};
}

// Shows a non-ok status in the #compat element; returns the status.
function showSchemaStatus(status) {
  const box = document.getElementById('compat');
  if (box && status.level !== 'ok') {
    box.textContent = status.message;
    box.style.display = '';
  }
  return status;
}

// Lower-case hex SHA-256 of an ArrayBuffer, or null when the browser offers
// no SubtleCrypto (it requires a secure context: https or localhost).
async function sha256Hex(buffer) {
  if (!(window.crypto && window.crypto.subtle)) return null;
  const digest = await window.crypto.subtle.digest('SHA-256', buffer);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
}

// Fills `box` with the export's completeness summary (meta.completeness /
// MANIFEST.completeness, see GDMLSceneBuilder.completeness()). The counts
// describe what the export contains, independent of what the viewer has
// hidden or not yet loaded. Exports made before it was recorded hide the box.
const COMPLETENESS_LABELS = [
  ['approximated', 'drawn with an approximated solid'],
  ['notMeshed', 'not drawn: solid could not be meshed'],
  ['excluded', 'not drawn by choice: containers/world'],
  ['truncated', 'not drawn: object/vertex budget reached'],
];
function renderCompleteness(box, completeness) {
  if (!box) return;
  box.replaceChildren();
  if (!completeness || !completeness.placements) {
    box.style.display = 'none';
    return;
  }
  box.style.display = '';
  const counts = completeness.placements;
  const drawn = counts.represented + counts.approximated;
  const bound = completeness.knownPlacementsIsLowerBound ? 'at least ' : '';
  const head = document.createElement('div');
  head.className = 'completeness-head';
  head.textContent = `Drew ${drawn.toLocaleString()} of ${bound}${completeness.knownPlacements.toLocaleString()} placements`
    + (completeness.complete ? ' (complete)' : '');
  box.appendChild(head);
  const row = (count, label, key) => {
    const el = document.createElement('div');
    el.className = 'completeness-row';
    el.dataset.status = key;
    const n = document.createElement('b');
    n.textContent = count.toLocaleString();
    el.append(n, ` ${label}`);
    box.appendChild(el);
  };
  for (const [key, label] of COMPLETENESS_LABELS) {
    if (counts[key]) row(counts[key], label, key);
  }
  if (completeness.worldOnly) {
    const note = document.createElement('div');
    note.className = 'completeness-row';
    note.dataset.status = 'worldOnly';
    note.textContent = 'The world is the only volume, so it is included.';
    box.appendChild(note);
  }
  for (const [tag, count] of Object.entries(completeness.unexpandedConstructs || {})) {
    row(count, `unexpanded <${tag}> daughter(s): contents unknown`, 'unexpanded');
  }
}

// Calls `request` when the view needs a new frame although nothing in it changed:
// another size or pixel ratio, or a page or pane that is shown again.
function watchView(canvas, request) {
  new ResizeObserver(request).observe(canvas);
  window.addEventListener('resize', request);
  // Moving the window to another screen changes only the pixel ratio.
  function watchPixelRatio() {
    matchMedia(`(resolution: ${window.devicePixelRatio}dppx)`)
      .addEventListener('change', () => { request(); watchPixelRatio(); }, {once: true});
  }
  watchPixelRatio();
  document.addEventListener('visibilitychange', request);
  window.addEventListener('pageshow', request);
}

// Printing shows a copy of the 3D view, because browsers can print a WebGL canvas
// empty: it does not keep its picture. `draw` must draw a frame at once. The view has
// another size on paper and is not drawn again for it, so it keeps its shape. Labels
// and scale bar are placed relative to the view and stay right.
function watchPrinting(canvas, draw) {
  const view = canvas.parentElement;
  let copy = null;
  function restore() {
    if (!copy) return;
    copy.remove();
    copy = null;
    view.style.cssText = '';
  }
  window.addEventListener('beforeprint', () => {
    restore();
    const width = canvas.clientWidth, height = canvas.clientHeight;
    // Nothing to show in a hidden pane or after the browser stopped the graphics.
    if (!width || !height || canvas.getContext('webgl').isContextLost()) return;
    draw();
    copy = document.createElement('canvas');
    copy.width = canvas.width; copy.height = canvas.height;
    copy.getContext('2d').drawImage(canvas, 0, 0);
    canvas.after(copy);
    // At most one page high. Exact colours keep the scale bar readable on a dark view
    // when the browser prints without backgrounds.
    view.style.cssText = `align-self:start;aspect-ratio:${width}/${height};max-width:calc(100vh*${width / height});`
      + '-webkit-print-color-adjust:exact;print-color-adjust:exact';
  });
  window.addEventListener('afterprint', restore);
}

// The button over the 3D view that hides the control panel, for small windows.
// The comparison page has its own switch for its panes.
function buildPanelToggle(onChange = () => {}) {
  const button = document.getElementById('togglePanel');
  if (window.frameElement && window.parent.compareInput) { button.hidden = true; return; }
  button.addEventListener('click', () => {
    const hidden = document.body.classList.toggle('controls-hidden');
    button.textContent = hidden ? 'Show panel' : 'Hide panel';
    button.setAttribute('aria-expanded', String(!hidden));
    onChange();
  });
}

// A message over the 3D view, with an optional button.
function showViewMessage(canvas, text, buttonLabel, onClick) {
  const box = document.createElement('div');
  box.id = 'webglMessage';
  box.setAttribute('role', 'alert');
  box.style.cssText = 'position:absolute;z-index:50;left:50%;top:50%;transform:translate(-50%,-50%);'
    + 'box-sizing:border-box;width:min(420px,calc(100% - 24px));padding:16px;border-radius:8px;'
    + 'font-size:14px;line-height:1.5;color:var(--text);background:var(--panel);border:1px solid var(--border)';
  box.textContent = text;
  if (buttonLabel) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = buttonLabel;
    button.style.cssText = 'display:block;width:auto;margin:12px 0 0;padding:6px 14px';
    button.addEventListener('click', onClick);
    box.appendChild(button);
  }
  canvas.parentElement.appendChild(box);
}

// The WebGL context of a viewer. Without WebGL it shows why the view is empty
// and stops the script. When the browser drops the context later, all buffers
// are gone; the viewer does not rebuild them but offers to reload the page.
function createViewerContext(canvas) {
  // Whether this is a pane of a --compare page, which has no page of its own
  // to reload. (frameElement is null inside a page from another site.)
  const inPane = Boolean(window.frameElement && window.parent.compareInput);
  const gl = canvas.getContext('webgl', {antialias: true, alpha: false});
  if (!gl) {
    // The script stops before the page can ask a pane to hide its controls.
    if (inPane) document.body.classList.add('controls-hidden');
    showViewMessage(canvas, 'This viewer needs WebGL, which is not available in this browser. '
      + 'Turn on hardware acceleration in the browser settings and restart the browser, or try another browser.');
    throw new Error('WebGL is not available in this browser.');
  }
  canvas.addEventListener('webglcontextlost', () => {
    showViewMessage(canvas, 'The browser stopped the 3D graphics, for example after a graphics driver reset, '
      + 'sleep mode or a shortage of graphics memory. Reload the page to show the geometry again. '
      + (inPane ? '' : 'To keep the current view, use Save view first and Load view after reloading.'),
    'Reload', () => (inPane ? window.parent : window).location.reload());
  }, {once: true});
  return gl;
}
