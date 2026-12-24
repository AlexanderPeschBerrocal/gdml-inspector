// The --compare page's overlay (#86): one standalone-viewer scene holding
// geometry A and geometry B, built in the browser from the two scenes the
// page already carries, so the overlay costs no page size.
//
// Every placement keeps its own path under a side root: 'A/<path>' and
// 'B/<path>', with two synthetic hierarchy roots 'A' and 'B'. Object ids and
// vertex ranges of B follow A's. Solids are keyed by GDML name; a B solid
// whose name A uses for different parameters becomes '<name> [B]' so each
// side's inspector shows its own parameters.

function overlayPath(side, path) { return `${side}/${path}`; }

// [side, path] for an overlay path, or null for the synthetic roots.
function overlaySplitPath(path) {
  const cut = path.indexOf('/');
  if (cut < 0) return null;
  return [path.slice(0, cut), path.slice(cut + 1)];
}

function overlaySum(x, y) {
  const out = Object.assign(Object.create(null), x);
  for (const [key, value] of Object.entries(y || {})) out[key] = (out[key] || 0) + value;
  return out;
}

function overlayUnionBox(a, b) {
  if (!a) return b || null;
  if (!b) return a;
  return [0, 1, 2].map(i => Math.min(a[i], b[i])).concat([3, 4, 5].map(i => Math.max(a[i], b[i])));
}

function overlayFeatureEdges(scenes) {
  if (!scenes.some(s => s.featureEdges)) return '';
  const masks = scenes.map(s => s.featureEdges
    ? Uint8Array.from(atob(s.featureEdges), ch => ch.charCodeAt(0))
    // A scene without masks draws every edge of its triangles.
    : new Uint8Array(s.positions.length / 9).fill(7));
  const all = new Uint8Array(masks.reduce((n, m) => n + m.length, 0));
  let offset = 0;
  for (const m of masks) { all.set(m, offset); offset += m.length; }
  let binary = '';
  for (let i = 0; i < all.length; i += 0x8000) binary += String.fromCharCode.apply(null, all.subarray(i, i + 0x8000));
  return btoa(binary);
}

function overlayMeta(a, b, labels) {
  const ma = a.scene.meta, mb = b.scene.meta;
  const stem = meta => (meta.sourceFile || 'geometry').replace(/\.[^.]+$/, '');
  const ca = ma.completeness, cb = mb.completeness;
  const input = side => side.scene.meta.provenance ? side.scene.meta.provenance.input : null;
  const sideWarnings = (side, meta) => (meta.warnings || []).map(w => `${side}: ${w}`);
  const sideDiagnostics = (side, meta, rename) => (meta.diagnostics || []).map(d => ({
    ...d,
    identifier: rename.get(d.identifier) || d.identifier,
    message: `${side}: ${d.message}`,
  }));
  return {
    ...ma,
    provenance: ma.provenance && {
      ...ma.provenance,
      // The viewer shows input.sha256; both digests identify the overlay.
      input: {
        file: `${labels.a} + ${labels.b}`,
        sha256: `${input(a) ? input(a).sha256 : ''}+${input(b) ? input(b).sha256 : ''}`,
      },
      inputs: {A: input(a), B: input(b)},
    },
    source: `${labels.a} + ${labels.b}`,
    sourceFile: `${stem(ma)}_vs_${stem(mb)}.overlay`,
    world: `${ma.world} + ${mb.world}`,
    worlds: ['A', 'B'],
    objects: ma.objects + mb.objects,
    vertices: ma.vertices + mb.vertices,
    triangles: ma.triangles + mb.triangles,
    bbox: overlayUnionBox(ma.bbox, mb.bbox),
    materials: overlaySum(ma.materials, mb.materials),
    materialColors: {...mb.materialColors, ...ma.materialColors},
    solidTypes: overlaySum(ma.solidTypes, mb.solidTypes),
    semanticVolumeCounts: overlaySum(ma.semanticVolumeCounts, mb.semanticVolumeCounts),
    warnings: [...sideWarnings('A', ma), ...sideWarnings('B', mb)],
    diagnostics: [...sideDiagnostics('A', ma, new Map()), ...sideDiagnostics('B', mb, b.solidRenames)],
    diagnosticSummary: {
      bySeverity: overlaySum(ma.diagnosticSummary?.bySeverity, mb.diagnosticSummary?.bySeverity),
      byCategory: overlaySum(ma.diagnosticSummary?.byCategory, mb.diagnosticSummary?.byCategory),
    },
    completeness: ca && cb ? {
      placements: overlaySum(ca.placements, cb.placements),
      knownPlacements: ca.knownPlacements + cb.knownPlacements,
      knownPlacementsIsLowerBound: ca.knownPlacementsIsLowerBound || cb.knownPlacementsIsLowerBound,
      unexpandedConstructs: overlaySum(ca.unexpandedConstructs, cb.unexpandedConstructs),
      complete: ca.complete && cb.complete,
    } : null,
  };
}

// `a` and `b` are {scene, hierarchy, solids} as embedded for the panes;
// `labels` are the page's display names. Returns the same shape.
function buildOverlay(a, b, labels) {
  const solids = Object.assign(Object.create(null), a.solids);
  const renames = new Map();
  for (const [name, info] of Object.entries(b.solids)) {
    if (!(name in solids)) solids[name] = info;
    else if (JSON.stringify(solids[name]) !== JSON.stringify(info)) {
      renames.set(name, `${name} [B]`);
      solids[`${name} [B]`] = info;
    }
  }
  const sides = [
    {side: 'A', input: a, objectOffset: 0, vertexOffset: 0, rename: new Map()},
    {side: 'B', input: b, objectOffset: a.scene.objects.length,
     vertexOffset: a.scene.positions.length / 3, rename: renames},
  ];
  const objects = [];
  const hierarchy = [];
  for (const {side, input, objectOffset, vertexOffset, rename} of sides) {
    for (const o of input.scene.objects) {
      objects.push({
        ...o,
        id: o.id + objectOffset,
        path: overlayPath(side, o.path),
        solid: rename.get(o.solid) || o.solid,
        firstVertex: o.firstVertex + vertexOffset,
      });
    }
    const label = side === 'A' ? labels.a : labels.b;
    hierarchy.push({
      path: side, parentPath: null, name: `${side}: ${label}`, semanticName: `${side}: ${label}`,
      volume: '', semanticVolume: '', isAssembly: false, rendered: false,
    });
    for (const node of input.hierarchy) {
      const copy = {
        ...node,
        path: overlayPath(side, node.path),
        parentPath: node.parentPath === null ? side : overlayPath(side, node.parentPath),
      };
      if (node.objectId !== undefined) copy.objectId = node.objectId + objectOffset;
      hierarchy.push(copy);
    }
  }
  const concat = (Type, key) => {
    const out = new Type(a.scene[key].length + b.scene[key].length);
    out.set(a.scene[key]);
    out.set(b.scene[key], a.scene[key].length);
    return out;
  };
  const ids = concat(Uint32Array, 'ids');
  const offset = a.scene.objects.length;
  for (let i = a.scene.ids.length; i < ids.length; i++) ids[i] += offset;
  const scene = {
    meta: overlayMeta(a, {...b, solidRenames: renames}, labels),
    positions: concat(Float32Array, 'positions'),
    colors: concat(Uint8Array, 'colors'),
    ids,
    featureEdges: overlayFeatureEdges([a.scene, b.scene]),
    objects,
  };
  return {scene, hierarchy, solids};
}
