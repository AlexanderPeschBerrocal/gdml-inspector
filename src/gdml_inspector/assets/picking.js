// Shared depth-correct picking (injected into both viewers).
//
// An exact, depth-tested render-to-texture pass: every vertex carries its
// object id as a colour (`objectId + 1` in the low three bytes, so a cleared
// (0,0,0,0) pixel decodes to "no object"), the scene is drawn once per click
// into an offscreen framebuffer under the same clipping the visible pass
// uses, and the clicked pixel is read back. Ids are limited to 24 bits.
//
//   const picker = createPicker(gl, {visibility: true});
//   const id = picker.pick(devX, devY, {
//     width, height, view, clip: clipData, // view: {mvp, origin}, see camera.js
//     draw: locs => { ...bind locs.pos / locs.idColor [/ locs.vis] and drawArrays },
//   });   // -> object id, or -1 for nothing
//
// `draw` supplies the geometry, so each viewer decides what is pickable
// (the standalone viewer: visible objects; the lazy viewer: loaded, visible
// chunks). The picker restores the viewport, framebuffer and program.
function createPicker(gl, {visibility = false, instanced = false} = {}) {
  function compile(type, source) {
    const s = gl.createShader(type); gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  const visDecl = visibility ? 'attribute float a_vis; varying float v_vis;' : '';
  const visSet = visibility ? 'v_vis = a_vis;' : '';
  const visTest = visibility ? 'if (v_vis < 0.5) discard;' : '';
  const fs = compile(gl.FRAGMENT_SHADER, CLIP_FRAGMENT_PRECISION + `
varying vec4 v_id_color; varying vec3 v_pos; ${visibility ? 'varying float v_vis;' : ''}
` + CLIP_GLSL + `
void main() {
  ${visTest}
  if (clipDiscard(v_pos)) discard;
  gl_FragColor = v_id_color;
}`);
  // One id program per geometry layout. The baked layout carries world-space
  // positions; the instanced layout carries local positions plus, per
  // instance, a 3x4 matrix (three vec4 rows), the id colour and visibility.
  function build(vertexSource, names) {
    const program = gl.createProgram();
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vertexSource));
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    const locs = {};
    for (const [key, attribute] of Object.entries(names)) {
      locs[key] = visibility || key !== 'vis' ? gl.getAttribLocation(program, attribute) : -1;
    }
    return {
      program, locs,
      uMvp: gl.getUniformLocation(program, 'u_mvp'), uOrigin: gl.getUniformLocation(program, 'u_origin'),
      clipLoc: clipLocations(gl, program),
    };
  }
  const baked = build(`
attribute vec3 a_pos; attribute vec4 a_id_color; ${visDecl}
${CAMERA_VERTEX_GLSL}varying vec4 v_id_color; varying vec3 v_pos;
void main() {
  gl_Position = u_mvp * vec4(a_pos - u_origin, 1.0);
  v_id_color = a_id_color;
  v_pos = a_pos;
  ${visSet}
}`, {pos: 'a_pos', idColor: 'a_id_color', vis: 'a_vis'});
  const inst = instanced ? build(`
attribute vec3 a_pos; attribute vec4 a_m0; attribute vec4 a_m1; attribute vec4 a_m2;
attribute vec4 a_id_color; ${visDecl}
${CAMERA_VERTEX_GLSL}varying vec4 v_id_color; varying vec3 v_pos;
void main() {
  vec4 p = vec4(a_pos, 1.0);
  vec3 world = vec3(dot(a_m0, p), dot(a_m1, p), dot(a_m2, p));
  vec3 relative = vec3(dot(a_m0.xyz, a_pos), dot(a_m1.xyz, a_pos), dot(a_m2.xyz, a_pos)) + (vec3(a_m0.w, a_m1.w, a_m2.w) - u_origin);
  gl_Position = u_mvp * vec4(relative, 1.0);
  v_id_color = a_id_color;
  v_pos = world;
  ${visSet}
}`, {pos: 'a_pos', m0: 'a_m0', m1: 'a_m1', m2: 'a_m2', idColor: 'a_id_color', vis: 'a_vis'}) : null;

  let fbo = null, texture = null, depth = null, fboWidth = 0, fboHeight = 0;
  function ensureFramebuffer(width, height) {
    if (fbo && fboWidth === width && fboHeight === height) return;
    if (!fbo) { fbo = gl.createFramebuffer(); texture = gl.createTexture(); depth = gl.createRenderbuffer(); }
    fboWidth = width; fboHeight = height;
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_STENCIL, width, height); // 24-bit depth
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, depth);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  // `draw(locs, api)` draws the baked geometry with `locs`; for instanced
  // geometry it calls api.useInstanced() (returning that program's locations)
  // and api.useBaked() to switch back.
  function pick(devX, devY, {width, height, view, clip, draw}) {
    if (devX < 0 || devY < 0 || devX >= width || devY >= height) return -1;
    const previousProgram = gl.getParameter(gl.CURRENT_PROGRAM);
    ensureFramebuffer(width, height);
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      return -1;
    }
    gl.viewport(0, 0, width, height);
    gl.disable(gl.BLEND);
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.clearColor(0, 0, 0, 0);
    gl.clearDepth(1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    function use(layout) {
      gl.useProgram(layout.program);
      setCameraUniforms(gl, layout.uMvp, layout.uOrigin, view);
      uploadClip(gl, layout.clipLoc, clip);
      return layout.locs;
    }
    const api = {
      useBaked: () => use(baked),
      useInstanced: () => use(inst),
    };
    draw(use(baked), api);
    const pixel = new Uint8Array(4);
    gl.readPixels(devX, devY, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, width, height);
    gl.useProgram(previousProgram);
    const encoded = pixel[0] + pixel[1] * 256 + pixel[2] * 65536;
    return encoded === 0 ? -1 : encoded - 1;
  }

  return {program: baked.program, locs: baked.locs, pick};
}

// Bind a per-vertex id attribute: a buffer of normalised RGBA bytes
// (objectId + 1, little-endian) or, when the data has none (a chunk exported
// before per-object ids), the constant "no object".
function bindIdAttribute(gl, loc, buffer) {
  if (loc < 0) return;
  if (buffer) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 4, gl.UNSIGNED_BYTE, true, 0, 0);
  } else {
    gl.disableVertexAttribArray(loc);
    gl.vertexAttrib4f(loc, 0, 0, 0, 0);
  }
}

// Bind a per-vertex visibility attribute (one byte per vertex, 0 = hidden) or,
// when there is none, the constant "visible".
function bindVisibilityAttribute(gl, loc, buffer) {
  if (loc < 0) return;
  if (buffer) {
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 1, gl.UNSIGNED_BYTE, false, 0, 0);
  } else {
    gl.disableVertexAttribArray(loc);
    gl.vertexAttrib1f(loc, 1);
  }
}
