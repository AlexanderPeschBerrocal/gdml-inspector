# GDML Inspector

GDML Inspector turns a Geant4 GDML file into an interactive 3D viewer that runs
offline in any web browser. It needs only Python 3.10 or newer: ROOT, Geant4 and a
JavaScript toolchain are not required.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshots/overview-light.png">
  <img src="assets/screenshots/overview-dark.png" alt="A collider detector cut open in the viewer, with its hierarchy and the details of a selected part">
</picture>

*A synthetic detector, cut open with a phi wedge in the standalone viewer.*

**New here?** [Install the package and open your first detector](getting-started.md),
then read the [user guide](user-guide.md).

The meshes are for visual inspection. Read
[fidelity and limitations](limitations.md) before you rely on a result.

```{toctree}
:hidden:
:caption: Using the tool

getting-started
user-guide
limitations
api
benchmarks
changelog
```

```{toctree}
:hidden:
:caption: Developing and validating

contributing
architecture
export-formats
testing
reference-validation
releasing
roadmap/README
```
