// Weighted blended order-independent transparency (McGuire and Bavoil, 2013),
// shared by both viewers.
//
// Opaque surfaces are drawn into an offscreen colour + depth target. Translucent
// surfaces are then drawn twice against that depth (no depth writes): once
// accumulating the revealage `product(1 - alpha)`, once accumulating
// `rgb * alpha * w` and `alpha * w` (additive blending; WebGL1 has no multiple
// render targets, so two passes). A full-screen composite blends
//     average colour * (1 - revealage) + opaque colour * revealage.
// The result does not depend on the order surfaces are drawn in. The weight `w`
// favours nearer surfaces (see oitWeight), so it is a plausible blend, not an
// exact layer-by-layer one; the offscreen targets have no multisampling.
//
// The sums need more than a half float: it ends at 65504, and with 11 significant
// bits a sum of equal terms stops growing after some 2000 of them, at a different
// point for each colour channel. So they are 32-bit floats where the browser can
// blend those (EXT_float_blend). Elsewhere, half floats add whole numbers, which is
// exact up to 2048 (here from -2048 on, so 4096 steps):
//   - the revealage pass also estimates each pixel's total weight,
//   - each surface adds its share of OIT_STEPS, rounded up or down at random so that
//     the mean is right. All channels share the random number, which depends only on
//     the pixel and the depth, so the same view always gives the same picture.
// The cost is a slight grain (1 to 2 %) where hundreds of surfaces overlap.
//
// A viewer's fragment shader includes `createOit(gl).glsl` and sets `u_pass`:
//   0 normal drawing (used when this technique is off or unsupported)
//   1 opaque pass       2 accumulation pass       3 revealage pass
const OIT_GLSL = `
uniform float u_pass; uniform vec3 u_eye; uniform vec3 u_dir; uniform float u_oit_scale;
float oitDepth(vec3 world) { return max(dot(world - u_eye, u_dir) / u_oit_scale, 0.0); }
// alpha * w
float oitWeight(float depth, float alpha) {
  return alpha * alpha * clamp(1.0 / (1e-3 + 0.1 * depth * depth * depth * depth), 0.01, 1000.0);
}
#ifdef OIT_ROUNDED
uniform highp sampler2D u_oit_estimate; uniform vec2 u_oit_size; uniform float u_oit_gain;
// The estimate must stay in the normal range of half floats, 2^-14 to 65504: a GPU may
// drop smaller values when it writes, blends or reads them. u_oit_gain (see oitGain)
// makes the largest weight 8, with which the sum stops growing far below 65504.
// Weights that are 65536 times smaller than that all count the same.
float oitScaledWeight(float depth, float alpha) { return max(oitWeight(depth, alpha) * u_oit_gain, 1.0 / 8192.0); }
float oitRandom(vec3 p) {
  p = fract(p * 0.1031);
  p += dot(p, p.zyx + 31.32);
  return fract((p.x + p.y) * p.z);
}
vec4 oitAccumulated(vec3 rgb, float depth, float alpha) {
  vec4 estimate = texture2D(u_oit_estimate, gl_FragCoord.xy / u_oit_size);
  // The estimate is itself a half-float sum, so it falls behind the true total as the
  // number of surfaces grows; this is a safe upper limit up to some 20000 of them.
  // The count ends at the smallest normal half float, whether or not smaller ones exist.
  float thousands = -log(max(estimate.g, 1.0 / 16384.0));
  float total = 1.1 * estimate.a * (1.0 + 0.5 * thousands + 4.0 * max(thousands - 9.0, 0.0));
  float share = oitScaledWeight(depth, alpha) / total * OIT_STEPS;
  // Twice, or evenly spaced surfaces would get related numbers.
  vec2 at = floor(gl_FragCoord.xy);
  float random = oitRandom(vec3(at, fract(depth * 3141.59) * 1024.0));
  random = oitRandom(vec3(random * 1024.0 + at.x, fract(depth * 977.13) * 1024.0, random * 331.0 + at.y));
  return floor(vec4(min(rgb, 1.0), 1.0) * share + random);
}
vec4 oitRevealed(float depth, float alpha) {
  // Multiplied: 1 - alpha, and 1 - 1/1024 to count surfaces. Added: the weight.
  return vec4(alpha, 1.0 / 1024.0, 0.0, oitScaledWeight(depth, alpha));
}
#else
vec4 oitAccumulated(vec3 rgb, float depth, float alpha) { return vec4(rgb, 1.0) * oitWeight(depth, alpha); }
vec4 oitRevealed(float depth, float alpha) { return vec4(alpha); }
#endif
// Returns false when the fragment must be dropped in this pass; otherwise sets
// \`out_color\` to what the pass writes.
bool oitOutput(vec3 world, vec4 color, out vec4 out_color) {
  out_color = color;
  if (u_pass < 0.5) return true;
  bool opaque = color.a >= 0.999;
  if (u_pass < 1.5) { out_color = vec4(color.rgb, 1.0); return opaque; }
  if (opaque) return false;
  float depth = oitDepth(world);
  out_color = u_pass < 2.5 ? oitAccumulated(color.rgb, depth, color.a) : oitRevealed(depth, color.a);
  return true;
}`;
// Aimed at per pixel by the rounded sums: 4096 less a margin for the random rounding.
const OIT_STEPS = 3600;
// The texture unit of the estimate, not used by anything else in the viewers.
const OIT_ESTIMATE_UNIT = 3;

// The point `u_eye` from which OIT_GLSL measures depth. It is the eye, moved towards
// geometry (from depth `near` on) that is so far away that its parts would all get
// the same weight. An orthographic view has no eye that parts could be behind: there
// it is always one `size` (u_oit_scale) in front of the geometry, at any zoom.
function oitEye(camera, eye, direction, near, size) {
  const shift = camera.projection === 'orthographic' ? near - size : Math.max(0, near - 1.6 * size);
  return eye.map((v, i) => v + shift * direction[i]);
}

// The factor that makes the largest possible oitWeight 8: that of a surface at depth
// `near` with a material that is not translucent itself. `opacity` is the global one.
function oitGain(camera, near, size, opacity) {
  const depth = camera.projection === 'orthographic' ? 1 : Math.min(near / size, 1.6);
  return 8 * (1e-3 + 0.1 * depth ** 4) / opacity ** 2;
}

// Whether a target with this pixel type can be drawn to here.
function oitRenderable(gl, type) {
  const texture = gl.createTexture(), fbo = gl.createFramebuffer(), depth = gl.createRenderbuffer();
  gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
  gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_STENCIL, 4, 4);
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 4, 4, 0, gl.RGBA, type, null);
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
  gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, depth);
  const complete = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  gl.deleteFramebuffer(fbo); gl.deleteTexture(texture); gl.deleteRenderbuffer(depth);
  return complete;
}

// The pixel types {sums, revealage} that can be blended here, or null.
function oitFloatTypes(gl) {
  const halfExt = gl.getExtension('OES_texture_half_float');
  const half = halfExt && gl.getExtension('EXT_color_buffer_half_float') && oitRenderable(gl, halfExt.HALF_FLOAT_OES)
    ? halfExt.HALF_FLOAT_OES : null;
  const float = gl.getExtension('OES_texture_float') && gl.getExtension('WEBGL_color_buffer_float')
    && gl.getExtension('EXT_float_blend') && oitRenderable(gl, gl.FLOAT) ? gl.FLOAT : null;
  if (float === null && half === null) return null;
  return {sums: float ?? half, revealage: half ?? float};
}

// Create it before the viewer's shaders, which include its `glsl`, and pass each
// program that uses them to `prepare`.
function createOit(gl) {
  const types = oitFloatTypes(gl);
  const oit = {supported: types !== null, glsl: OIT_GLSL, prepare: () => {}};
  if (!oit.supported) return oit;
  const rounded = types.sums !== gl.FLOAT;
  const programs = [];
  let blank = null; // bound to the estimate's unit except while it is read
  if (rounded) {
    oit.glsl = `\n#define OIT_ROUNDED\n#define OIT_STEPS ${OIT_STEPS.toFixed(1)}\n` + OIT_GLSL;
    blank = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + OIT_ESTIMATE_UNIT);
    gl.bindTexture(gl.TEXTURE_2D, blank);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
    gl.activeTexture(gl.TEXTURE0);
    oit.prepare = program => {
      gl.useProgram(program);
      gl.uniform1i(gl.getUniformLocation(program, 'u_oit_estimate'), OIT_ESTIMATE_UNIT);
      programs.push([program, gl.getUniformLocation(program, 'u_oit_size')]);
    };
  }

  let width = 0, height = 0;
  let depth = null, scene = null, accum = null, reveal = null;
  function target(pixelType) {
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, pixelType, null);
    for (const [name, value] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) {
      gl.texParameteri(gl.TEXTURE_2D, name, value);
    }
    const fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, depth);
    return {texture, fbo};
  }
  function release(t) { if (t) { gl.deleteFramebuffer(t.fbo); gl.deleteTexture(t.texture); } }
  function resize(w, h) {
    if (w === width && h === height && scene) return;
    release(scene); release(accum); release(reveal);
    if (depth) gl.deleteRenderbuffer(depth);
    width = w; height = h;
    depth = gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
    // WebGL1's plain depth format has 16 bits: at detector scale that cannot tell
    // surfaces some centimetres apart. With a stencil part it has 24.
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_STENCIL, w, h);
    scene = target(gl.UNSIGNED_BYTE); accum = target(types.sums); reveal = target(types.revealage);
    for (const [program, size] of programs) { gl.useProgram(program); gl.uniform2f(size, w, h); }
  }

  const compile = (kind, source) => {
    const s = gl.createShader(kind); gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  };
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, 'attribute vec2 a_quad; varying vec2 v_uv; void main() { v_uv = a_quad * 0.5 + 0.5; gl_Position = vec4(a_quad, 0.0, 1.0); }'));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, `precision highp float; varying vec2 v_uv;
// Samplers are lowp by default: some GPUs would then read 32-bit sums as half floats.
uniform sampler2D u_scene; uniform highp sampler2D u_accum; uniform highp sampler2D u_reveal; uniform float u_sum_start;
void main() {
  vec3 opaque = texture2D(u_scene, v_uv).rgb;
  vec4 sum = texture2D(u_accum, v_uv) - u_sum_start;
  float revealage = texture2D(u_reveal, v_uv).r;
  vec3 average = sum.a > 0.0 ? sum.rgb / sum.a : opaque;
  gl_FragColor = vec4(mix(average, opaque, revealage), 1.0);
}`));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  const quadLoc = gl.getAttribLocation(program, 'a_quad');
  const quad = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);

  // Pass 1: opaque surfaces into the colour + depth target.
  oit.begin = (w, h) => { resize(w, h); gl.bindFramebuffer(gl.FRAMEBUFFER, scene.fbo); gl.viewport(0, 0, w, h); };
  // Passes 2 and 3: translucent surfaces against the opaque depth. `draw(pass)`
  // draws them with that `u_pass`.
  const sumStart = rounded ? -2048 : 0;
  oit.drawTranslucent = draw => {
    gl.enable(gl.DEPTH_TEST); gl.depthMask(false); gl.enable(gl.BLEND);
    gl.bindFramebuffer(gl.FRAMEBUFFER, reveal.fbo);
    gl.clearColor(1, 1, 1, rounded ? 0 : 1); gl.clear(gl.COLOR_BUFFER_BIT);
    if (rounded) gl.blendFuncSeparate(gl.ZERO, gl.ONE_MINUS_SRC_COLOR, gl.ONE, gl.ONE);
    else gl.blendFunc(gl.ZERO, gl.ONE_MINUS_SRC_COLOR);
    draw(3);
    gl.bindFramebuffer(gl.FRAMEBUFFER, accum.fbo);
    gl.clearColor(sumStart, sumStart, sumStart, sumStart); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.blendFunc(gl.ONE, gl.ONE);
    if (rounded) bindEstimate(reveal.texture);
    draw(2);
    if (rounded) bindEstimate(blank);
  };
  function bindEstimate(texture) {
    gl.activeTexture(gl.TEXTURE0 + OIT_ESTIMATE_UNIT);
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.activeTexture(gl.TEXTURE0);
  }
  // Blend everything onto the canvas.
  oit.composite = () => {
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, width, height);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.depthMask(true);
    gl.useProgram(program);
    for (let i = 0; i < 8; i++) gl.disableVertexAttribArray(i); // only the quad's array may be enabled
    [[scene, 'u_scene'], [accum, 'u_accum'], [reveal, 'u_reveal']].forEach(([t, name], unit) => {
      gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t.texture);
      gl.uniform1i(gl.getUniformLocation(program, name), unit);
    });
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1f(gl.getUniformLocation(program, 'u_sum_start'), sumStart);
    gl.bindBuffer(gl.ARRAY_BUFFER, quad);
    gl.enableVertexAttribArray(quadLoc); gl.vertexAttribPointer(quadLoc, 2, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    gl.disableVertexAttribArray(quadLoc);
  };
  return oit;
}
