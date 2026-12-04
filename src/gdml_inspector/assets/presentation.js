// Display backgrounds and foreground contrast, shared by both offline viewers.
function presentationRgb(hex) {
  return [1, 3, 5].map(at => parseInt(hex.slice(at, at + 2), 16) / 255);
}
function presentationLuminance(rgb) {
  const linear = rgb.map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
  return linear[0] * .2126 + linear[1] * .7152 + linear[2] * .0722;
}
function presentationInk(rgb) {
  const luminance = presentationLuminance(rgb);
  // Choose whichever of black/white has the greater contrast ratio.
  return (luminance + .05) / .05 >= 1.05 / (luminance + .05) ? [0, 0, 0] : [1, 1, 1];
}
function validateBackground(value) {
  return Boolean(value && !Array.isArray(value)
    && ['theme', 'custom'].includes(value.mode)
    && typeof value.color === 'string' && /^#[0-9a-f]{6}$/i.test(value.color));
}
function presentationColors(state, dark, override = null) {
  const background = override || (state.mode === 'custom' ? presentationRgb(state.color)
    : dark ? [.027, .067, .122] : [.985, .99, 1]);
  const ink = presentationInk(background);
  const adaptive = state.mode === 'custom' || override !== null;
  return {
    background,
    wire: adaptive ? [...ink, 1] : dark ? [1, 1, 1, .42] : [.02, .04, .08, .35],
    highlight: adaptive ? [...ink, 1] : [1, .82, .2, .5],
  };
}
const PRESENTATION_PRESETS = {
  opaque: {opacity: 100, wireframe: false, fill: true, oit: false},
  translucent: {opacity: 45, wireframe: false, fill: true, oit: true},
  wireframe: {opacity: 100, wireframe: true, fill: false, oit: false},
};
function presentationPresetState(name, appearance, materials) {
  if (!Object.hasOwn(PRESENTATION_PRESETS, name)) throw new Error('Unknown presentation preset');
  const overrides = new Map(appearance.materials.map(m => [m.name, m]));
  return {
    ...PRESENTATION_PRESETS[name],
    appearance: {
      palette: appearance.palette,
      materials: [...materials].sort().map(name => ({...overrides.get(name), name, opacity: 1})),
      placements: [],
    },
  };
}
function buildPresentationPanel(root, {dark, onChange, onPreset, presetsSupported = true, canWireframe = true}) {
  let state = {mode: 'theme', color: '#ffffff'};
  let fill = true, preset = 'custom', operation = 0;
  root.innerHTML = `
    <label for="presentationPreset">Presentation preset</label>
    <select id="presentationPreset" ${presetsSupported ? '' : 'disabled'}>
      <option value="custom">Custom</option><option value="opaque">Opaque</option>
      <option value="translucent">Translucent</option><option value="wireframe" ${canWireframe ? '' : 'disabled'}>Wireframe</option>
    </select>
    <label class="row"><input type="checkbox" id="fillSurfaces" checked> Filled surfaces</label>
    <div class="muted">Presets reset opacity overrides and preserve colours, camera, clipping, filters and selection.${presetsSupported ? '' : ' Re-export this older geometry to enable presets.'}${canWireframe ? '' : ' Wireframe-only drawing is unavailable in this browser.'}</div>
    <label for="viewBackground">View background</label>
    <select id="viewBackground"><option value="theme">Follow panel theme</option><option value="custom">Custom colour</option></select>
    <label class="row" for="viewBackgroundColour">Colour <input type="color" id="viewBackgroundColour" value="#ffffff"></label>
    <button id="resetBackground" type="button">Reset background</button>`;
  const $ = id => root.querySelector('#' + id);
  function sync() {
    $('viewBackground').value = state.mode;
    $('viewBackgroundColour').value = state.color;
    $('viewBackgroundColour').disabled = state.mode === 'theme';
    $('fillSurfaces').checked = fill;
    $('presentationPreset').value = preset;
  }
  function changed() { sync(); onChange(); }
  $('viewBackground').onchange = () => { state.mode = $('viewBackground').value; changed(); };
  $('viewBackgroundColour').oninput = () => { state.color = $('viewBackgroundColour').value; changed(); };
  $('resetBackground').onclick = () => { state = {mode: 'theme', color: '#ffffff'}; changed(); };
  function customize() { operation++; preset = 'custom'; sync(); }
  $('fillSurfaces').onchange = () => { fill = $('fillSurfaces').checked; customize(); onChange(); };
  $('presentationPreset').onchange = async () => {
    const name = $('presentationPreset').value;
    if (name === 'custom') { customize(); return; }
    if (!presetsSupported || (name === 'wireframe' && !canWireframe)) { sync(); return; }
    const ticket = ++operation;
    if (await onPreset(name, () => ticket === operation) !== false && ticket === operation) preset = name;
    sync();
  };
  sync();
  return {
    state: () => ({...state}),
    set(value) { state = {...value}; sync(); },
    colors: override => presentationColors(state, dark(), override),
    dark: () => presentationInk(presentationColors(state, dark()).background)[0] === 1,
    fill: () => fill,
    preset: () => preset,
    customize,
    setFill(value) { fill = value; sync(); },
    setPreset(value) { operation++; preset = value; sync(); },
  };
}
