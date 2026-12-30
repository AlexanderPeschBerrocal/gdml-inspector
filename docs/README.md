# Documentation

Start with the project README to [install GDML Inspector](../README.md#installation)
and [open the bundled detector example](../README.md#quick-start).

## Using the tool

| Guide | What it answers |
| --- | --- |
| [User guide](user-guide.md) | How do I navigate, inspect, filter, clip, export and share a geometry? |
| [Fidelity and limitations](limitations.md) | Which GDML constructs are supported, and what can an export omit or approximate? |
| [Python API](api.md) | How do I read placements, meshes, transforms and diagnostics in Python? |
| [Benchmarks](benchmarks.md) | How do I measure performance, and what do previous measurements show? |

## Developing and validating

| Guide | What it answers |
| --- | --- |
| [Contributing](contributing.md) | How do I set up the development environment and prepare a change? |
| [Architecture](architecture.md) | How do parsing, meshing, exporters and browser components fit together? |
| [Export formats](export-formats.md) | How are HTML, chunks, metadata and saved views represented and versioned? |
| [Testing](testing.md) | Which checks should I run, and what do they establish? |
| [Reference validation](reference-validation.md) | Which placement conventions were independently checked against ROOT? |
| [Releasing](releasing.md) | How do I prepare, publish or recover a release? |

[The roadmap](roadmap/README.md) links remaining work to GitHub issues.
[The changelog](../CHANGELOG.md) records shipped changes and compatibility policy.

Usage belongs in the user guide, fidelity caveats in limitations, internal
contracts in architecture/export formats, and measurements in benchmarks.
Historical results retain their original scope; they are not current performance
or conformance guarantees.
