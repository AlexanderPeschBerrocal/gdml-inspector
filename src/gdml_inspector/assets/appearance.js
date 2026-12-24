// Material and placement appearance, shared by both offline viewers.
// Overrides replace the backend alpha, then the global opacity multiplies it.
// Placement overrides stay with their path when selection changes.
const APPEARANCE_PALETTE = ['#0072b2', '#e69f00', '#009e73', '#cc79a7', '#d55e00', '#56b4e9', '#f0e442'];

function validateAppearance(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)
      || !['backend', 'accessible'].includes(raw.palette)
      || !Array.isArray(raw.materials) || !Array.isArray(raw.placements)) return false;
  const opacity = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
  const unique = (entries, key) => new Set(entries.map(e => e[key])).size === entries.length;
  return raw.materials.every(e => e && typeof e.name === 'string'
    && (e.color === undefined || (typeof e.color === 'string' && /^#[0-9a-f]{6}$/i.test(e.color)))
    && (e.opacity === undefined || opacity(e.opacity)))
    && raw.placements.every(e => e && typeof e.path === 'string' && opacity(e.opacity))
    && unique(raw.materials, 'name') && unique(raw.placements, 'path');
}

function buildAppearancePanel(root, {materials, onChange, supported = true}) {
  const names = Object.keys(materials).sort();
  const colourOf = name => (Object.hasOwn(materials, name) ? materials[name] : undefined);
  const indices = new Map(names.map((name, index) => [name, index]));
  let palette = 'backend', overrides = new Map(), placements = new Map(), selectedPath = null;
  root.innerHTML = `
    <label for="materialPalette">Palette</label>
    <select id="materialPalette"><option value="backend">Backend colours</option><option value="accessible">Colour vision friendly (7 colours)</option></select>
    <label for="appearanceMaterial">Material</label><select id="appearanceMaterial"></select>
    <label class="row" for="materialColour">Colour <input id="materialColour" type="color"></label>
    <label class="row"><input id="materialOpacityOverride" type="checkbox"> Override material opacity</label>
    <label class="row" for="materialOpacity">Opacity (%) <input id="materialOpacity" type="range" min="0" max="100" value="100"></label>
    <button id="resetMaterialAppearance" type="button">Reset this material</button>
    <div id="appearanceSelection" class="muted">Select a placement to change its opacity.</div>
    <label class="row"><input id="placementOpacityOverride" type="checkbox"> Override selected placement opacity</label>
    <label class="row" for="placementOpacity">Opacity (%) <input id="placementOpacity" type="range" min="0" max="100" value="100"></label>
    <button id="resetAppearance" type="button">Reset all appearance</button>
    <div class="muted">Opacity overrides multiply the global slider. Placement overrides stay with their path. Palette colours repeat after seven materials; names remain the key.</div>`;
  const $ = id => root.querySelector('#' + id);
  for (const name of names) $('appearanceMaterial').add(new Option(name, name));

  function rgba(material, base, path = null) {
    const result = [...(base || colourOf(material) || [128, 128, 128, 255])];
    const entry = overrides.get(material);
    const index = indices.get(material) ?? -1;
    const hex = entry?.color || (palette === 'accessible' && index >= 0 ? APPEARANCE_PALETTE[index % APPEARANCE_PALETTE.length] : null);
    if (hex) for (let i = 0; i < 3; i++) result[i] = parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16);
    const alpha = placements.has(path) ? placements.get(path) : entry?.opacity;
    if (alpha !== undefined) result[3] = Math.round(alpha * 255);
    return result;
  }
  function css(material) {
    const c = rgba(material);
    return `rgba(${c[0]},${c[1]},${c[2]},${Math.max(c[3] / 255, .35)})`;
  }
  function sync() {
    $('materialPalette').value = palette;
    const name = $('appearanceMaterial').value, entry = overrides.get(name), c = rgba(name);
    $('materialColour').value = '#' + c.slice(0, 3).map(v => v.toString(16).padStart(2, '0')).join('');
    $('materialOpacityOverride').checked = entry?.opacity !== undefined;
    $('materialOpacity').value = Math.round((entry?.opacity ?? (colourOf(name)?.[3] ?? 255) / 255) * 100);
    $('materialOpacity').disabled = entry?.opacity === undefined;
    $('placementOpacityOverride').disabled = selectedPath === null;
    $('placementOpacityOverride').checked = placements.has(selectedPath);
    $('placementOpacity').disabled = selectedPath === null || !placements.has(selectedPath);
    $('placementOpacity').value = Math.round((placements.get(selectedPath) ?? 1) * 100);
    $('appearanceSelection').textContent = selectedPath || 'Select a placement to change its opacity.';
    if (!supported) {
      for (const control of root.querySelectorAll('input, select, button')) control.disabled = true;
      $('appearanceSelection').textContent = 'Appearance controls need placement metadata. Re-export this older geometry.';
    }
  }
  function changed() { sync(); return onChange(); }
  function editMaterial(edit) {
    const name = $('appearanceMaterial').value;
    if (!name) return;
    const entry = {...overrides.get(name)};
    edit(entry);
    if (Object.keys(entry).length) overrides.set(name, entry); else overrides.delete(name);
    changed();
  }
  $('appearanceMaterial').onchange = sync;
  $('materialPalette').onchange = () => { palette = $('materialPalette').value; changed(); };
  $('materialColour').oninput = () => editMaterial(e => { e.color = $('materialColour').value; });
  $('materialOpacityOverride').onchange = () => editMaterial(e => {
    if ($('materialOpacityOverride').checked) e.opacity = +$('materialOpacity').value / 100;
    else delete e.opacity;
  });
  $('materialOpacity').oninput = () => editMaterial(e => { e.opacity = +$('materialOpacity').value / 100; });
  $('resetMaterialAppearance').onclick = () => { overrides.delete($('appearanceMaterial').value); changed(); };
  $('placementOpacityOverride').onchange = () => {
    if (selectedPath === null) return;
    if ($('placementOpacityOverride').checked) placements.set(selectedPath, +$('placementOpacity').value / 100);
    else placements.delete(selectedPath);
    changed();
  };
  $('placementOpacity').oninput = () => {
    if (selectedPath !== null) { placements.set(selectedPath, +$('placementOpacity').value / 100); changed(); }
  };
  $('resetAppearance').onclick = () => { palette = 'backend'; overrides.clear(); placements.clear(); changed(); };
  sync();
  return {
    rgba, css,
    opacity: (material, path) => placements.get(path) ?? overrides.get(material)?.opacity ?? 1,
    active: () => palette !== 'backend' || overrides.size > 0 || placements.size > 0,
    select(path) { selectedPath = path; sync(); },
    state() {
      return {
        palette,
        materials: [...overrides].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0).map(([name, value]) => ({name, ...value})),
        placements: [...placements].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0).map(([path, opacity]) => ({path, opacity})),
      };
    },
    set(state, paths) {
      const unknown = [];
      palette = state.palette; overrides.clear(); placements.clear();
      for (const {name, ...entry} of state.materials) {
        if (Object.hasOwn(materials, name)) overrides.set(name, entry);
        else unknown.push({kind: 'appearance material', value: name});
      }
      for (const {path, opacity} of state.placements) {
        if (paths.has(path)) placements.set(path, opacity);
        else unknown.push({kind: 'appearance placement', value: path});
      }
      sync();
      return unknown;
    },
  };
}
