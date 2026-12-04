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
function buildPresentationPanel(root, {dark, onChange}) {
  let state = {mode: 'theme', color: '#ffffff'};
  root.innerHTML = `
    <label for="viewBackground">View background</label>
    <select id="viewBackground"><option value="theme">Follow panel theme</option><option value="custom">Custom colour</option></select>
    <label class="row" for="viewBackgroundColour">Colour <input type="color" id="viewBackgroundColour" value="#ffffff"></label>
    <button id="resetBackground" type="button">Reset background</button>`;
  const $ = id => root.querySelector('#' + id);
  function sync() {
    $('viewBackground').value = state.mode;
    $('viewBackgroundColour').value = state.color;
    $('viewBackgroundColour').disabled = state.mode === 'theme';
  }
  function changed() { sync(); onChange(); }
  $('viewBackground').onchange = () => { state.mode = $('viewBackground').value; changed(); };
  $('viewBackgroundColour').oninput = () => { state.color = $('viewBackgroundColour').value; changed(); };
  $('resetBackground').onclick = () => { state = {mode: 'theme', color: '#ffffff'}; changed(); };
  sync();
  return {
    state: () => ({...state}),
    set(value) { state = {...value}; sync(); },
    colors: override => presentationColors(state, dark(), override),
    dark: () => presentationInk(presentationColors(state, dark()).background)[0] === 1,
  };
}
