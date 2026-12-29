// Mouse, touch and keyboard navigation of the 3D view (injected into both
// viewers).
//
//   attachNavigation(canvas, {
//     orbit: (dx, dy) => {}, pan: (dx, dy) => {},  // CSS pixels, as dragged
//     zoom: factor => {},                          // multiplies the distance
//     click: event => {},                          // a click that was not a drag
//   });
//
// One pointer rotates (pans with Shift); two fingers pan and pinch to zoom.
// With the canvas focused, the arrow keys do what dragging that way does.

const NAVIGATION_KEY_STEP = 20; // CSS pixels of dragging per key press
const NAVIGATION_KEY_ZOOM = 1.15;
// CSS pixels the pointer may move in a click. A pen has a fine tip, as a mouse has.
const NAVIGATION_CLICK_SLOP = 4;
const NAVIGATION_TOUCH_CLICK_SLOP = 12;
const NAVIGATION_ARROWS = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]};

function attachNavigation(canvas, {orbit, pan, zoom, click}) {
  canvas.tabIndex = 0;
  canvas.setAttribute('role', 'application');
  canvas.setAttribute('aria-label', '3D view. Arrow keys rotate, Shift and arrow keys pan, plus and minus zoom.');
  canvas.style.touchAction = 'none'; // the browser must not scroll or zoom the page instead

  const pointers = new Map(); // id -> last position of each pressed pointer
  let shift = false;
  // The browser sends a click after a drag too. A press counts as a drag once
  // it has been too far from its start, even if it returns, or had two fingers.
  let press = null; // {x, y, slop, dragged}, from the first pointer down to the click
  const trackPress = e => {
    if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) > press.slop) press.dragged = true;
  };
  // Middle and spread of the pressed pointers.
  const gesture = () => {
    const [a, b = a] = pointers.values();
    return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, spread: Math.hypot(a.x - b.x, a.y - b.y)};
  };
  canvas.addEventListener('pointerdown', e => {
    if (pointers.size >= 2) return;
    pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    if (pointers.size === 1) {
      const slop = e.pointerType === 'touch' ? NAVIGATION_TOUCH_CLICK_SLOP : NAVIGATION_CLICK_SLOP;
      press = {x: e.clientX, y: e.clientY, slop, dragged: false};
    } else if (press) press.dragged = true;
    shift = e.shiftKey;
    canvas.setPointerCapture(e.pointerId); // keep dragging outside the canvas
  });
  canvas.addEventListener('pointermove', e => {
    if (!pointers.has(e.pointerId)) return;
    trackPress(e);
    const before = gesture();
    pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
    const after = gesture();
    const dx = after.x - before.x, dy = after.y - before.y;
    if (pointers.size === 2) {
      pan(dx, dy);
      if (before.spread > 0 && after.spread > 0) zoom(before.spread / after.spread);
    } else if (shift) pan(dx, dy);
    else orbit(dx, dy);
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    canvas.addEventListener(type, e => {
      if (type === 'pointerup' && pointers.has(e.pointerId)) trackPress(e);
      pointers.delete(e.pointerId);
      // No click follows a cancelled gesture or the release of another button.
      if (!pointers.size && (type === 'pointercancel' || e.button > 0)) press = null;
    });
  }
  // With page text selected, the browser would drag the text instead. It then
  // sends no more pointer events, not even the release.
  canvas.addEventListener('dragstart', e => e.preventDefault());
  canvas.addEventListener('click', e => {
    // A click from a script (detail 0) does not belong to a press.
    const dragged = press && press.dragged && e.detail !== 0;
    if (!pointers.size) press = null; // else another button is still dragging
    if (!dragged) click(e);
  });
  canvas.addEventListener('wheel', e => { e.preventDefault(); zoom(Math.exp(e.deltaY * 0.001)); }, {passive: false});
  canvas.addEventListener('keydown', e => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const arrow = NAVIGATION_ARROWS[e.key];
    if (arrow) (e.shiftKey ? pan : orbit)(arrow[0] * NAVIGATION_KEY_STEP, arrow[1] * NAVIGATION_KEY_STEP);
    else if (e.key === '+' || e.key === '=') zoom(1 / NAVIGATION_KEY_ZOOM);
    else if (e.key === '-' || e.key === '_') zoom(NAVIGATION_KEY_ZOOM);
    else return;
    e.preventDefault();
  });
}
