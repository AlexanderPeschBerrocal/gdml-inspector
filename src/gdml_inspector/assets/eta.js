// Pseudorapidity lines (#98), injected into both viewers.
//
// Lines from the origin at fixed eta, polar angle theta = 2 atan(exp(-eta))
// from the +z (beam) axis, drawn in the r-z plane that faces the camera: the
// plane holding z and whichever screen direction (right or up) lies more
// across the beam. Each eta is drawn on both sides of the beam line and ends
// on the detector envelope, the cylinder around z that holds the scene's
// bounding box. Only the side towards screen right/up carries a label.

const ETA_VALUES = [0, 1, -1, 2, -2, 3, -3, 4, -4];
const ETA_COLOR = '#a855f7';
const ETA_RGBA = [168, 85, 247, 255];
const ETA_VERTEX_COUNT = ETA_VALUES.length * 4;

function etaTheta(eta) { return 2 * Math.atan(Math.exp(-eta)); }

function etaText(eta) { return `η=${eta < 0 ? `−${-eta}` : eta}`; }

// bbox is [xmin, ymin, zmin, xmax, ymax, zmax] in mm.
function etaEnvelope(bbox) {
  const r = Math.max(Math.abs(bbox[0]), Math.abs(bbox[1]), Math.abs(bbox[3]), Math.abs(bbox[4]));
  const z = Math.max(Math.abs(bbox[2]), Math.abs(bbox[5]));
  return {r: r || 1, z: z || 1};
}

// A box around everything drawn as lines: the eta lines and axes of `axisLength`.
function lineBounds(envelope, axisLength) {
  const r = Math.max(envelope.r, axisLength), z = Math.max(envelope.z, axisLength);
  return [-r, -r, -z, r, r, z];
}

// The unit transverse (x, y) direction of the plane facing the camera, from a
// column-major model-view-projection matrix: its first two rows point along
// screen right and screen up.
function etaTransverse(mvp) {
  let best = null, bestShare = -1;
  for (const row of [0, 1]) {
    const x = mvp[row], y = mvp[row + 4], z = mvp[row + 8];
    const length = Math.hypot(x, y, z);
    if (length < 1e-12) continue;
    const share = Math.hypot(x, y) / length;
    if (share > bestShare + 1e-9) { bestShare = share; best = [x, y]; }
  }
  const n = best ? Math.hypot(best[0], best[1]) : 0;
  return n > 1e-9 ? [best[0] / n, best[1] / n] : [1, 0];
}

// {positions: Float32Array of ETA_VERTEX_COUNT line vertices, labels: [{text, point}]}
function etaLines(mvp, envelope) {
  const [ux, uy] = etaTransverse(mvp);
  const positions = new Float32Array(ETA_VERTEX_COUNT * 3);
  const labels = [];
  let k = 0;
  for (const eta of ETA_VALUES) {
    const theta = etaTheta(eta), s = Math.sin(theta), c = Math.cos(theta);
    const t = Math.min(
      s > 1e-12 ? envelope.r / s : Infinity,
      Math.abs(c) > 1e-12 ? envelope.z / Math.abs(c) : Infinity,
    );
    for (const side of [1, -1]) {
      const end = [side * ux * s * t, side * uy * s * t, c * t];
      positions.set([0, 0, 0, ...end], k);
      k += 6;
      if (side === 1) labels.push({text: etaText(eta), point: end});
    }
  }
  return {positions, labels};
}

// Places one absolutely positioned label per entry of `labels` inside
// `container`, which shares the canvas's positioned parent.
function placeEtaLabels(container, labels, mvp, canvas, enabled) {
  while (container.children.length < labels.length) {
    const span = document.createElement('span');
    span.className = 'axis-label eta-label';
    container.appendChild(span);
  }
  [...container.children].forEach((span, i) => {
    const label = labels[i];
    if (!enabled || !label) { span.style.display = 'none'; return; }
    const [x, y, z] = label.point;
    const tx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
    const ty = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
    const tw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
    if (tw <= 0) { span.style.display = 'none'; return; }
    span.textContent = label.text;
    span.style.display = 'block';
    span.style.left = ((tx / tw * 0.5 + 0.5) * canvas.clientWidth) + 'px';
    span.style.top = ((-ty / tw * 0.5 + 0.5) * canvas.clientHeight) + 'px';
  });
}
