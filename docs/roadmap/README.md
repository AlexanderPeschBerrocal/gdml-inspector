# Feature roadmap

[Documentation index](../README.md)

This page records what is implemented and what remains, as of 2026-12-21.
Current behaviour and its limits are described in the [user guide](../user-guide.md)
and [limitations](../limitations.md). The numbered files next to this page are
historical copies of the original proposals, not descriptions of the current
implementation; the linked GitHub issues keep their discussion and acceptance
criteria.

## Completed

| Area | Issues |
| --- | --- |
| GDML parsing and reference validation; replicas, divisions, parameterised volumes, file references, quantities and matrices | [#1], [#87] |
| Solid meshing: 17 primitive types and exact Booleans | [#83], [#104] |
| Volume hierarchy, filters, picking and the placement inspector | [#2], [#3], [#4] |
| Clipping planes and phi cutaways | [#5] |
| Rendering: transparency, feature-edge wireframes, material colours and opacity, backgrounds and presets, η lines | [#6], [#75], [#76], [#77], [#98] |
| Large scenes: instancing and lazy loading | [#7] |
| Diagnostics, completeness reports and strict validation | [#8] |
| Geometry comparison: structural diff, side-by-side and overlay compare page | [#9], [#85], [#86], [#88] |
| Portable exports, saved views and bundles | [#10] |
| glTF/GLB export | [#11] |

## Open

- [#101]: benchmark a lower render resolution during camera motion.
- [#19]: a navigable documentation site with build checks; the contributor guide exists.
- [#23]: an optional, tested Docker distribution.
- [#25]: internal module boundaries; refactor in small steps when a feature needs it.
- Further solid types (`elcone`, `paraboloid`, `hype`, `arb8`, `genericPolycone`,
  `genericPolyhedra`, twisted solids, `scaledSolid`, `multiUnion`) still need the
  pyg4ometry backend. No issue tracks them yet.

## Not planned

- [#12]: ROOT Explorer will drop its GDML features, so it will not share this
  parser. `gdml_inspector.api` remains the public Python API for reading geometry.
- [#13]: material maps and ray-budget overlays. Material-budget studies live in
  a separate package, PRISM; this package stays a geometry viewer.

## Original proposals

- [#1: Consolidate GDML parsing with ROOT Explorer and validate geometry fidelity](01-gdml-fidelity.md)
- [#2: Add a searchable physical-volume hierarchy with isolate, hide, and focus actions](02-hierarchy.md)
- [#3: Unify material, volume-name, path, and solid filters across viewer modes](03-filters.md)
- [#4: Implement depth-correct object picking and a detailed placement inspector](04-picking.md)
- [#5: Add Cartesian clipping planes and consistent phi cutaway controls](05-clipping.md)
- [#6: Improve rendering quality, transparency, wireframe, and camera presentation](06-rendering.md)
- [#7: Scale large geometries with instancing, bounded preprocessing, and robust lazy loading](07-performance.md)
- [#8: Expose structured fidelity diagnostics, exportable warnings, and strict validation](08-diagnostics.md)
- [#9: Compare two GDML geometries with semantic change reports and synchronised views](09-geometry-diff.md)
- [#10: Make offline exports reproducible, shareable, and restorable with saved view state](10-portable-exports.md)
- [#11: Export geometry to glTF/GLB for external rendering and presentation tools](11-gltf.md)
- [#12: Expose a small geometry API and migrate ROOT Explorer to the shared implementation](12-root-explorer.md)
- [#13: Support optional material-map and ray-budget overlays through an external tools interface](13-material-overlays.md)

[#1]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/1
[#2]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/2
[#3]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/3
[#4]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/4
[#5]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/5
[#6]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/6
[#7]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/7
[#8]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/8
[#9]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/9
[#10]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/10
[#11]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/11
[#12]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/12
[#13]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/13
[#19]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/19
[#23]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/23
[#25]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/25
[#75]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/75
[#76]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/76
[#77]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/77
[#83]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/83
[#85]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/85
[#86]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/86
[#87]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/87
[#88]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/88
[#98]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/98
[#101]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/101
[#104]: https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/104
