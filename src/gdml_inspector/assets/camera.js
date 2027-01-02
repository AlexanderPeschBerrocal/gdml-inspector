// Shared camera maths (injected into both viewers): the matrices, the
// perspective/orthographic choice, the length scale bar and the fit rule.
//
// The camera orbits `viewCenter + pan` at distance `dist`, looking with `up`.
// A projection change never moves the eye: the orthographic view is sized so
// the plane through the target shows exactly what the perspective one does
// there, which keeps axis views, picking and the scale bar consistent.
//
// The field of view spans the smaller side of the picture. So what fits at a
// distance fits in every window shape, and a camera shared by views of different
// shapes, or a screenshot with another shape, keeps showing it.

const CAMERA_FOV_DEG = 45;
const CAMERA_HALF_FOV_TAN = Math.tan(CAMERA_FOV_DEG * Math.PI / 360);
const CAMERA_ORBIT_STEP = 0.006; // radians per CSS pixel
const CAMERA_ORBIT_LIMIT = 1.55; // radians above or below the plane across `up`
const CAMERA_UP_LIMIT = 1e-9; // smallest angle (radians) between `up` and the line of sight

function mat4mul(a, b) {
  const o = new Float32Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
  return o;
}
function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function orthographic(halfHeight, aspect, near, far) {
  const halfWidth = halfHeight * aspect, nf = 1 / (near - far);
  return new Float32Array([1 / halfWidth, 0, 0, 0, 0, 1 / halfHeight, 0, 0, 0, 0, 2 * nf, 0, 0, 0, (far + near) * nf, 1]);
}
function lookAt(eye, target, up) {
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  const zl = Math.hypot(zx, zy, zz); zx /= zl; zy /= zl; zz /= zl;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  const xl = Math.hypot(xx, xy, xz); xx /= xl; xy /= xl; xz /= xl;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0, -(xx * eye[0] + xy * eye[1] + xz * eye[2]), -(yx * eye[0] + yy * eye[1] + yz * eye[2]), -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1]);
}

// From the target to the eye, with length 1.
function cameraToEye({yaw, pitch}) {
  return [Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw)];
}
// {up, replaced}: a direction that lookAt can use for the camera of a saved view.
// `up` stays as it is if possible. One that is zero or along the line of sight is
// replaced by the y axis; if the camera looks along that axis, by the direction that
// is up on the screen when the camera tilts there with this yaw.
// viewstate.py warns about the same views: change both together.
function usableUp({yaw, pitch, up}) {
  const largest = Math.max(...up.map(Math.abs));
  const scaled = up.map(v => v / (largest || 1)), length = Math.hypot(...scaled) || 1;
  const unit = scaled.map(v => v / length);
  const e = cameraToEye({yaw, pitch});
  const across = d => Math.hypot(d[1] * e[2] - d[2] * e[1], d[2] * e[0] - d[0] * e[2], d[0] * e[1] - d[1] * e[0]);
  if (across(unit) > CAMERA_UP_LIMIT) {
    // Products of extreme lengths leave the range of numbers; only those are rescaled.
    return {up: largest > 1e-100 && largest < 1e100 ? up.slice() : unit, replaced: false};
  }
  if (across([0, 1, 0]) > CAMERA_UP_LIMIT) return {up: [0, 1, 0], replaced: true};
  const side = up[1] < 0 ? -1 : 1; // upside down stays upside down
  return {up: [-Math.sin(pitch) * Math.sin(yaw), Math.cos(pitch), -Math.sin(pitch) * Math.cos(yaw)].map(v => side * v), replaced: true};
}

// camera: {yaw, pitch, dist, panX, panY, panZ, viewCenter, up, projection ('perspective' | 'orthographic')}
function cameraTarget(camera) {
  return [camera.viewCenter[0] + camera.panX, camera.viewCenter[1] + camera.panY, camera.viewCenter[2] + camera.panZ];
}
function cameraEye(camera) {
  const [cx, cy, cz] = cameraTarget(camera);
  return [
    cx + camera.dist * Math.cos(camera.pitch) * Math.sin(camera.yaw),
    cy + camera.dist * Math.sin(camera.pitch),
    cz + camera.dist * Math.cos(camera.pitch) * Math.cos(camera.yaw),
  ];
}
// The vertex shaders work with 32-bit floats. Far from the origin, a world position
// times a matrix that holds the large camera distance rounds the depth by more than
// the size of a small part. So positions are first taken relative to an origin near
// the camera target, and the matrix is the one for those relative positions. The
// origin is rounded to 32 bits here, so that the shader subtracts the same value.
const CAMERA_VERTEX_GLSL = `
uniform mat4 u_mvp; uniform vec3 u_origin;
`;
function cameraOrigin(camera) { return cameraTarget(camera).map(Math.fround); }
function setCameraUniforms(gl, mvpLocation, originLocation, view) {
  gl.uniformMatrix4fv(mvpLocation, false, view.mvp);
  gl.uniform3fv(originLocation, view.origin);
}
// Half the picture's height at distance 1 from the eye, for aspect = width / height.
function cameraHalfHeight(aspect) { return CAMERA_HALF_FOV_TAN * Math.max(1, 1 / aspect); }
// [near, far]: the depths between which everything in `box` is drawn. They follow
// the camera and enclose the box closely, so that no part of it is cut off at any
// distance and the depth buffer resolves thin layers. An orthographic view has no
// eye that parts could be behind, so there near may be negative.
//
// In perspective near must be positive. Seen from outside the box, everything shown
// is further away than near. From inside, parts closer to the eye than 1/500 of the
// box or 1/10 of the distance to the target are cut off.
function cameraRange(camera, aspect, box) {
  const eye = cameraEye(camera), target = cameraTarget(camera);
  const half = [0, 1, 2].map(i => (box[i + 3] - box[i]) / 2);
  const toCentre = [0, 1, 2].map(i => (box[i + 3] + box[i]) / 2 - eye[i]);
  const forward = target.map((v, i) => (v - eye[i]) / camera.dist);
  const centre = toCentre.reduce((sum, v, i) => sum + v * forward[i], 0);
  const reach = half.reduce((sum, v, i) => sum + v * Math.abs(forward[i]), 0);
  const size = 2 * Math.hypot(...half) || camera.dist;
  // Room for the rounding of the 32-bit matrix, also for a very distant camera.
  const margin = 0.01 * size + 1e-5 * camera.dist;
  let near = centre - reach - margin, far = centre + reach + margin;
  if (camera.projection !== 'orthographic') {
    // The depth of a point in the corner of the picture, relative to its distance.
    const halfHeight = cameraHalfHeight(aspect);
    const corner = 1 / Math.hypot(1, halfHeight, halfHeight * aspect);
    const outside = Math.hypot(...toCentre.map((v, i) => Math.max(0, Math.abs(v) - half[i])));
    near = Math.max(near, 0.99 * outside * corner, Math.min(size / 500, camera.dist / 10));
    far = Math.max(far, 2 * near); // the box may be behind the eye
  }
  return [near, far];
}
// The matrix for positions relative to `origin`; by default for world positions.
function cameraMatrix(camera, aspect, near, far, origin = [0, 0, 0]) {
  const halfHeight = cameraHalfHeight(aspect);
  const relative = p => p.map((v, i) => v - origin[i]);
  const projection = camera.projection === 'orthographic'
    ? orthographic(camera.dist * halfHeight, aspect, near, far)
    : perspective(2 * Math.atan(halfHeight), aspect, near, far);
  return mat4mul(projection, lookAt(relative(cameraEye(camera)), relative(cameraTarget(camera)), camera.up));
}
// {yaw, pitch, up} after dragging the picture by (dx, dy) CSS pixels: the camera
// turns around `up`, which stays vertical on the screen. (yaw and pitch are always
// measured from the y axis, whatever `up` is.)
function orbitedCamera(camera, dx, dy) {
  const turn = dx * CAMERA_ORBIT_STEP, tilt = dy * CAMERA_ORBIT_STEP;
  // A saved view may already be steeper than the limit: it does not jump there.
  const tilted = angle => {
    const limit = Math.max(CAMERA_ORBIT_LIMIT, Math.abs(angle));
    return Math.max(-limit, Math.min(limit, angle + tilt));
  };
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const length = Math.hypot(...camera.up);
  const up = camera.up.map(v => v / length);
  const toEye = cameraToEye(camera);
  const height = dot(toEye, up);
  const across = toEye.map((v, i) => v - height * up[i]);
  const width = Math.hypot(...across);
  // Around the y axis this is a change of yaw and pitch. So is a view along its own
  // `up`, which has no vertical direction to keep.
  if (up[1] === 1 || !(width > CAMERA_UP_LIMIT)) {
    return {yaw: camera.yaw + turn, pitch: tilted(camera.pitch), up: [0, 1, 0]};
  }
  const a = across.map(v => v / width);
  const b = [up[1] * a[2] - up[2] * a[1], up[2] * a[0] - up[0] * a[2], up[0] * a[1] - up[1] * a[0]]; // up x a
  const angle = tilted(Math.atan2(height, width));
  const [x, y, z] = up.map((v, i) => Math.sin(angle) * v + Math.cos(angle) * (Math.cos(turn) * a[i] + Math.sin(turn) * b[i]));
  return {yaw: Math.atan2(x, z), pitch: Math.atan2(y, Math.hypot(x, z)), up: camera.up.slice()};
}
// The distance after zooming by `factor` in a scene of size `radius`. A distance
// beyond the limits (a saved view, or a linked view of a larger scene) does not
// jump to them; it can only be changed towards them.
function zoomedDistance(dist, factor, radius) {
  return Math.max(Math.min(radius * 0.01, dist), Math.min(Math.max(radius * 50, dist), dist * factor));
}

// Millimetres per CSS pixel on the plane through the target (the only plane
// where a perspective view has a single scale; an orthographic view has it everywhere).
// `sidePx` is the smaller side of the picture.
function millimetresPerPixel(camera, sidePx) {
  return 2 * camera.dist * CAMERA_HALF_FOV_TAN / sidePx;
}
// The pan [x, y, z] after dragging the picture by (dx, dy) CSS pixels: the target
// moves against the drag in the plane of the screen, so that what is at its depth
// (in an orthographic view: everything) stays under the pointer.
// The pan stays as it is if there is no such move: a canvas without height has no scale.
function draggedPan(camera, dx, dy, sidePx) {
  const toEye = cameraEye({...camera, viewCenter: [0, 0, 0], panX: 0, panY: 0, panZ: 0});
  const view = lookAt(toEye, [0, 0, 0], camera.up); // rows: right, up, towards the eye
  const scale = millimetresPerPixel(camera, sidePx);
  const pan = [camera.panX, camera.panY, camera.panZ];
  const moved = pan.map((v, i) => v + (dy * view[4 * i + 1] - dx * view[4 * i]) * scale);
  return moved.every(Number.isFinite) ? moved : pan;
}
// The 1-2-5 length (in mm) closest to `targetPx` pixels wide, and its label.
function scaleBarFor(camera, sidePx, targetPx = 110) {
  const perPixel = millimetresPerPixel(camera, sidePx);
  const wanted = perPixel * targetPx;
  const decade = Math.pow(10, Math.floor(Math.log10(wanted)));
  const length = [1, 2, 5, 10].map(m => m * decade).reduce((best, v) => (Math.abs(v - wanted) < Math.abs(best - wanted) ? v : best));
  return {mm: length, px: length / perPixel, label: formatLength(length)};
}
// The bar's intended length in a view of this width: shorter in a narrow one, so
// that the bar (up to 1.43 times as long) fits with its margins of 48 px in all.
function scaleBarTarget(viewWidth) { return Math.max(10, Math.min(110, (viewWidth - 48) / 1.45)); }
function formatLength(mm) {
  const trim = v => String(Number(v.toPrecision(3)));
  if (mm >= 1000) return `${trim(mm / 1000)} m`;
  if (mm >= 1) return `${trim(mm)} mm`;
  return `${trim(mm * 1000)} µm`;
}

// The camera target and distance that frame a box [x0, y0, z0, x1, y1, z1]:
// 1.6 times its diagonal (the sphere around it fits with margin, from every
// direction, in both projections and in every window shape), never closer than
// `minimum`. Used by fit-all, fit-selection and the hierarchy's Focus.
function fitBox(box, minimum) {
  const centre = [(box[0] + box[3]) / 2, (box[1] + box[4]) / 2, (box[2] + box[5]) / 2];
  const diagonal = Math.hypot(box[3] - box[0], box[4] - box[1], box[5] - box[2]);
  // A single point (no extent) gets a small fixed window rather than zero.
  return {centre, dist: Math.max(1.6 * (diagonal || minimum * 2.5), minimum)};
}
