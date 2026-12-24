// Simple shading of surfaces, shared by both viewers, so that the faces of an
// opaque solid can be told apart.
//
// The fragment shader takes the face normal from the screen-space derivatives of
// the surface position, so exports need no normals. For a visible surface that
// normal always points towards the viewer, whatever the winding. The light moves
// with the camera, from a little above and to the right: with a light exactly at
// the camera, faces seen at equal angles would look the same. A face turned
// towards the light keeps its material colour; others get darker, never brighter.
//
// The position is taken relative to the camera target (SHADING_VERTEX_GLSL, set
// v_shade = shadePosition(world)): far from the origin a world coordinate has too
// few digits left for the differences between neighbouring pixels.
//
// A fragment shader needs SHADING_EXTENSION as its first line (GLSL wants
// #extension before anything else) and calls shadeSurface() before any discard.
const SHADING_EXTENSION = `
#ifdef GL_OES_standard_derivatives
#extension GL_OES_standard_derivatives : enable
#endif
`;
const SHADING_VERTEX_GLSL = `
uniform vec3 u_target; varying vec3 v_shade;
vec3 shadePosition(vec3 world) { return world - u_target; }
`;
const SHADING_GLSL = `
uniform vec3 u_light; // zero: no shading
varying vec3 v_shade;
float shadeSurface() {
#ifdef GL_OES_standard_derivatives
  vec3 normal = cross(dFdx(v_shade), dFdy(v_shade));
  float size = length(normal);
  if (dot(u_light, u_light) > 0.5 && size > 0.0) return min(1.0, 0.45 + 0.6 * max(dot(normal / size, u_light), 0.0));
#endif
  return 1.0;
}`;

// Unit vector towards the light, from the column-major camera matrix (its first
// two rows point right and up on the screen) and the viewing direction.
function shadingLight(mvp, direction) {
  const unit = v => { const n = Math.hypot(...v) || 1; return v.map(x => x / n); };
  const right = unit([mvp[0], mvp[4], mvp[8]]), up = unit([mvp[1], mvp[5], mvp[9]]), look = unit(direction);
  return unit([0, 1, 2].map(i => 0.35 * right[i] + 0.5 * up[i] - look[i]));
}
