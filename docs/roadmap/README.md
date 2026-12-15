# Feature roadmap

The [user-guide capability table](../user-guide.md#existing-capabilities) describes
the current viewers. This index distinguishes completed work from remaining
scope as of 2026-12-09. The adjacent Markdown files are historical copies of
the original proposals, not descriptions of the current implementation; the
linked GitHub issues retain their discussion and acceptance criteria.

## Completed core work

Parsing and reference validation (#1), hierarchy (#2), filters (#3), picking
(#4), clipping (#5), the initial rendering improvements (#6), large-scene
export and loading (#7), diagnostics (#8), portable exports and saved views
(#10), and glTF export (#11) are implemented. Their limits remain documented
in [limitations.md](../limitations.md). Material colours and material/placement
opacity (#75), configurable backgrounds and presets (#77), and feature-edge
wireframes (#76) are complete. The palette remains opt-in by the issue's agreed
compatibility policy.

## Original proposals

- [#1: Consolidate GDML parsing with ROOT Explorer and validate geometry fidelity](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/1) — [local description](01-gdml-fidelity.md)
- [#2: Add a searchable physical-volume hierarchy with isolate, hide, and focus actions](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/2) — [local description](02-hierarchy.md)
- [#3: Unify material, volume-name, path, and solid filters across viewer modes](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/3) — [local description](03-filters.md)
- [#4: Implement depth-correct object picking and a detailed placement inspector](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/4) — [local description](04-picking.md)
- [#5: Add Cartesian clipping planes and consistent phi cutaway controls](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/5) — [local description](05-clipping.md)
- [#6: Improve rendering quality, transparency, wireframe, and camera presentation](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/6) — [local description](06-rendering.md)
- [#7: Scale large geometries with instancing, bounded preprocessing, and robust lazy loading](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/7) — [local description](07-performance.md)
- [#8: Expose structured fidelity diagnostics, exportable warnings, and strict validation](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/8) — [local description](08-diagnostics.md)
- [#9: Compare two GDML geometries with semantic change reports and synchronised views](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/9) — [local description](09-geometry-diff.md)
- [#10: Make offline exports reproducible, shareable, and restorable with saved view state](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/10) — [local description](10-portable-exports.md)
- [#11: Export geometry to glTF/GLB for external rendering and presentation tools](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/11) — [local description](11-gltf.md)
- [#12: Expose a small geometry API and migrate ROOT Explorer to the shared implementation](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/12) — [local description](12-root-explorer.md)
- [#13: Support optional material-map and ray-budget overlays through an external tools interface](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/13) — [local description](13-material-overlays.md)

## Remaining work

- [#9: Geometry comparison](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/9): semantic JSON/text reports exist with the coverage limits documented in [limitations](../limitations.md#geometry-comparison). The report compares the parsed structure ([#88](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/88)), and `--compare` shows two files side by side with linked cameras ([#85](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/85)). The page also lists, colours and frames the report's changes ([#86](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/86)), and links clipping between the panes; an overlay mode remains open there.
- [#83: Solid fidelity](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/83): the Python backend meshes ten primitive types and exact Booleans of their meshes; further solid types remain. [#87: Placement coverage and completeness](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/87): per-placement completeness reporting exists; expanding replica/division/parameterised/file daughters and quantity/matrix definitions remains. These are follow-ups to the completed foundational parsing work in #1, not claims of full GDML conformance.
- [#12: ROOT Explorer integration](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/12): the public geometry API exists; the consumer adapter and shared parity fixtures remain cross-repository work.
- [#13: Material overlays](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/13): an external-data interface remains planned. Material computation stays in DRIFT or separate tools.
- [#19: Documentation site](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/19): the contributor guide exists; a navigable site and documentation build checks remain.
- [#23: Optional Docker distribution](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/23) remains planned.
- [#25: Internal boundaries](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/25): continue small refactors when a concrete feature needs them.
