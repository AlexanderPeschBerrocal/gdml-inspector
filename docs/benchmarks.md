# Benchmarks and stress testing

[Documentation index](README.md) · [Resource limits](limitations.md#rendering-and-size-limits)

The repository includes a redistributable stress generator and benchmark runner
in `benchmarks/` (not the installed wheel). Use them to measure a particular
checkout and machine; the tables below preserve historical runs, not current
performance guarantees.

## Running

Set up the [development environment](contributing.md#development-setup) first.
Browser runs need Chromium installed; `--backend pyg4ometry` also needs that extra.

```bash
# Synthetic scenes (generated on the fly; nothing is committed)
uv run --no-sync python benchmarks/run_benchmarks.py --sizes small medium nested large

# Real detector files, with browser measurements (needs the browser group)
uv run --no-sync python benchmarks/run_benchmarks.py --gdml detector.gdml --browser --backend pyg4ometry

# Just generate a scene to export by hand
uv run --no-sync python benchmarks/stress_gdml.py stress.gdml --placements 20000 --logical 100
```

Add `--single-layer` to generate one layer.

`stress_gdml.py` writes a deterministic GDML file: `--placements` objects
sharing `--logical` distinct logical volumes (so repetition is
placements / logical), in a `flat` or `nested` layout (`--group-size` children per
container), cycling boxes, tubes and cones with varying sizes, with names that
spread the objects over several lazy layers. To exercise one solid larger than a
chunk, export with `--chunk-vertices` below a tube's vertex count.

`run_benchmarks.py` exports each scenario in standalone and lazy mode, each in
its own process, with the caps raised so scene size rather than a cap limits the
run. `--repeat N` repeats each export (median time, highest RSS), `--json FILE`
keeps the raw results, `--browser-timeout` bounds how long a page may take to
load before it is recorded as "did not load".

## What is measured

| Column | Meaning |
| --- | --- |
| time (s) | wall time of the export process |
| peak RSS (MiB) | peak resident memory of that process (`wait4` `ru_maxrss`) |
| output (MiB) | bytes written: the HTML, plus for lazy the chunks, manifest assets and `placements.json` |
| initial transfer (MiB) | lazy only: the HTML plus the chunks the default layers fetch (`placements.json` is fetched on demand and not counted) |
| load (s) | browser: time until the page is usable (standalone: tree rendered; lazy: **Load all** finished) |
| fps | browser: frames per second while the camera rotates; **software WebGL here, see below** |
| JS heap (MiB) | browser: `performance.memory.usedJSHeapSize` after loading (approximate) |
| est. GPU (MiB) | lazy: layout-aware buffer estimate. Current baked chunks use 22 B/vertex; instanced chunks use 13 B/unique mesh vertex plus 53 B/instance. Active appearance overrides add 4 B/instance. |

## Historical measurements

The following tables come from several stages of development. Their original
run dates and exact commit IDs were not recorded here; feature-stage descriptions
are the available provenance. The documentation revision date is not a measurement
date. No numbers have been remeasured during this documentation cleanup.

Current code includes instancing, metadata sharding, incremental chunk spilling,
compact placement records and feature-edge masks. Each table below describes the
stage it measured. Do not combine them into one current baseline.

### Before instancing

These runs predate instancing, metadata sharding and feature-edge masks. Turning
instancing off today does not reproduce all of those historical conditions.

Measured on one Linux machine (64 cores, 124 GB RAM, Python 3.12.16), exports
with `--quality fast`, browser metrics from headless Chromium using **software
WebGL (SwiftShader)**. The frame rates therefore describe the software rasteriser
and say nothing about a real GPU; compare runs on the same machine only. Time and
RSS are single runs. Regenerate with the commands above before comparing.

| scenario | mode | time (s) | peak RSS (MiB) | output (MiB) | initial transfer (MiB) | load (s) | fps | JS heap (MiB) | est. GPU (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| synthetic-small (2,000 placements, 40 logical) | standalone | 0.8 | 98.1 | 9.9 | - | 1.0 | 23 | 42.6 | - |
| synthetic-small (2,000 placements, 40 logical) | lazy | 0.6 | 53.5 | 5.3 | 0.1 | 0.5 | 25 | 9.5 | 4.3 |
| synthetic-medium (20,000 placements, 100 logical) | standalone | 7.0 | 737.8 | 101.5 | - | 8.8 | 3 | 391.0 | - |
| synthetic-medium (20,000 placements, 100 logical) | lazy | 4.7 | 185.3 | 52.6 | 0.2 | 6.0 | 3 | 40.1 | 43.0 |
| synthetic-nested (20,000 placements, 100 logical) | standalone | 7.0 | 728.5 | 98.5 | - | 6.0 | 3 | 368.1 | - |
| synthetic-nested (20,000 placements, 100 logical) | lazy | 4.8 | 181.5 | 52.9 | 0.3 | 15.4 | 3 | 12.1 | 43.0 |
| synthetic-large (100,000 placements, 200 logical) | standalone | 37.1 | 3618.5 | 514.7 | - | did not load | - | - | - |
| synthetic-large (100,000 placements, 200 logical) | lazy | 23.2 | 786.5 | 264.0 | 0.3 | 79.2 | 1 | 51.0 | 215.9 |
| COCOA geantino scan (python backend, 7,405 placements) | standalone | 3.0 | 346.6 | 55.5 | - | 7.5 | 2 | 149.7 | - |
| COCOA geantino scan (python backend, 7,405 placements) | lazy | 1.9 | 105.1 | 20.7 | 0.2 | 3.6 | 3 | 20.7 | 13.2 |
| COCOA geantino scan (pyg4ometry, 7,405 placements) | standalone | 25.6 | 2268.0 | 317.4 | - | 15.0 | 1 | 852.6 | - |
| COCOA geantino scan (pyg4ometry, 7,405 placements) | lazy | 18.2 | 750.9 | 91.5 | 0.2 | 12.2 | 1 | 48.1 | 87.6 |

### Effect of instancing (`--instancing off` against the default `auto`)

Lazy exports, `--quality fast`, same machine and software WebGL as above.

| scene | instancing | output (MiB) | chunk bytes | est. GPU (MiB) | load (s) |
| --- | --- | ---: | ---: | ---: | ---: |
| synthetic-medium (20,000 placements, 100 logical) | off | 52.6 | 41.2 | 43.0 | 5.5 |
| synthetic-medium | auto | 14.7 | 3.2 | 3.0 | 3.2 |
| COCOA, python backend | off | 20.7 | 12.8 | 13.2 | 3.3 |
| COCOA, python backend | auto | 9.7 | 1.8 | 1.5 | 2.4 |
| COCOA, pyg4ometry backend (4.4 million vertices) | off | 91.5 | 83.6 | 87.6 | 12.8 |
| COCOA, pyg4ometry backend | auto | 11.2 | 3.3 | 3.2 | 3.5 |

(The metadata then occupied 11.4 MiB for the synthetic scene and 7.9 MiB for
COCOA; total output also includes the HTML shell.) Instancing shrinks the real detector's chunks about 25-fold
and its GPU buffers about 27-fold; the monolithic `placements.json` dominated the remaining output at that stage.
The later metadata-sharding measurements below document the next improvement. Frame rates on
software WebGL were no better (the synthetic scene went from 3 to 1 frames per
second): software rasterisation pays for the extra matrix work per vertex, so a
real GPU measurement is still needed before claiming a rendering speed-up.

### Feature-edge mask overhead

Compared the parent of the feature-edge change against the new implementation
on the same Linux x86_64 machine (Python 3.12.16, Python backend, `--quality
fast`, instancing `auto`, one run per case, no browser). Export times and peak
RSS varied slightly between processes; the extra output bytes are the stable
cost to watch.

| scene | mode | before time / RSS / output | with masks time / RSS / output |
| --- | --- | ---: | ---: |
| synthetic-small (2,000 placements, 40 logical) | standalone | 0.9 s / 101.2 MiB / 10.0 MiB | 0.8 s / 99.5 MiB / 10.0 MiB |
| synthetic-small (2,000 placements, 40 logical) | lazy | 0.6 s / 37.5 MiB / 1.1 MiB | 0.6 s / 37.0 MiB / 1.1 MiB |
| synthetic-medium (20,000 placements, 100 logical) | standalone | 7.2 s / 747.1 MiB / 101.5 MiB | 7.2 s / 749.1 MiB / 102.4 MiB |
| synthetic-medium (20,000 placements, 100 logical) | lazy | 4.7 s / 122.0 MiB / 7.3 MiB | 5.0 s / 124.3 MiB / 7.4 MiB |

The classifier is cached per solid. The mask adds one byte per triangle in the
standalone HTML (base64 encoded), one byte per vertex in baked lazy chunks, or
one byte per unique mesh vertex in instanced chunks. These runs show about
0.9 MiB extra output for the medium standalone scene and 0.1 MiB for lazy
instancing; peak RSS and time stayed within run-to-run noise.

### Effect of splitting the placements metadata

The single `placements.json` became a compact index plus per-chunk detail shards
(see [placement metadata](export-formats.md#placement-metadata)). Same machine, `--quality fast`:

| scene | single file | index | shards (all) | a first pick fetches |
| --- | ---: | ---: | ---: | --- |
| COCOA, 7,405 placements | 7.9 MiB | 0.96 MiB | 2.6 MiB | about 1.0 MiB (index + one 90 KiB shard) |
| synthetic, 20,000 placements | 11.4 MiB | 0.93 MiB | 3.0 MiB | index + one shard |
| synthetic, 100,000 placements | 58 MiB | 4.9 MiB | 15.4 MiB | index + one shard |

The whole output is smaller too (COCOA, Python backend, instancing on: 9.7 to
5.3 MiB) because the index no longer repeats fields per node and per object.

### Effect of writing finished parts early (export memory)

Lazy exports of 100,000 placements, `--instancing off`, `--quality fast`, peak RSS
of the export process (single runs, same machine):

| scene | before | after | notes |
| --- | ---: | ---: | --- |
| one layer (`large-one-layer`) | 679 MiB | 482 MiB | parts spill as they fill; time 23.9 s to 23.3 s |
| many small layers (`large`) | 708 MiB | 555 MiB | needs `--memory-budget 64`; the default 512 MiB is not reached |

Spilling bounds the chunk *geometry*; the rest (about 2.3 KB of Python
hierarchy and object records per placement, plus the parsed GDML tree, roughly
400 MiB of the 482) was untouched. A profile at 100,000 placements before
compacting: parsed GDML tree 141 MiB, hierarchy 142 MiB, object table 91 MiB, chunk
arrays 211 MiB.

### Effect of compacting the per-placement records

The hierarchy and the object table moved from a dict per node and per object to
columns (arrays plus shared string references); the lazy exporter reads them
directly. Same scenes and settings (peak RSS, single runs):

| scene | after spilling | after compacting |
| --- | ---: | ---: |
| one layer, 100,000 placements | 482 MiB | 279 MiB |
| many layers, `--memory-budget 64` | 555 MiB | 335 MiB |
| many layers, default budget | 708 MiB (no spill) | 415 MiB |

Export CPU time was unchanged (22.0 s against 22.4 s of user time on the one-layer
scene); wall times in this run are not comparable with the earlier ones because the
output went to a network disk. The parsed GDML tree (about 1.4 KB per placement) is
now the largest single cost; replacing ElementTree with a streaming parse is not
done.

### Effect of limiting redraws while loading

**Load all** requests all layers together and redraws at most four times per second
while they arrive; before, it loaded one layer after the other and redrew after each.
Same export of `synthetic-nested` (20,000 placements, 629 chunks), headless Chromium
with software WebGL on a shared machine, single runs:

| | load (s) | redraws |
| --- | ---: | ---: |
| before | 53.2 | 151 |
| after | 1.3 | 2 |

Software rendering makes each redraw slow; expect a smaller gain on a real GPU.

## Interpreting the historical results

- The pre-instancing runs duplicated triangles for repeated placements; later
  instancing measurements show the reduction in stored geometry and GPU buffers.
  This is not a measured hardware-GPU frame-rate improvement.
- Chunk spilling and compact placement records reduced export memory in the
  recorded cases. XML and placement metadata still grow with scene size; the
  open-array budget is not a total-memory cap.
- One historical 100,000-placement standalone page (515 MiB HTML) failed to load
  within 150 seconds on software WebGL. This is a result for that fixture and
  environment, not a universal placement-count limit.
- Metadata sharding reduced the transfer needed for first inspection. The entire
  index is still loaded, and loading all geometry still transfers all its chunks.
- Backend tessellation changed vertex counts substantially for the recorded COCOA
  input. Compare fidelity, settings and backend versions alongside timings.

## Recording a new measurement

Record the run date, exact Git commit, tool/backend versions, OS/CPU/RAM,
GPU/renderer, input identity, command/options and repeat count. Save raw results
with `--json FILE`; use `--repeat N` for repeated export measurements. Distinguish
local from network storage and software from hardware rendering. Report changed
settings explicitly and compare like-for-like runs. Keep results from different
machines separate rather than replacing their labels or implying a single speed.
