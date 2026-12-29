"""Export GDML geometry to glTF 2.0 (.gltf + .bin) or self-contained GLB.

Builds a true node hierarchy (not a flat world-space scene like the other
two exporters): each GDML placement becomes a glTF node with its own local
transform, nested under its parent exactly as in the source GDML, so
repeated logical shapes share one glTF mesh by reference instead of each
being baked into world space separately. Units are converted from this
project's native millimetres to glTF's metres; GDML's conventional Z-up
axes are left as-is (see docs/limitations.md) rather than guessing a
"helpful" remap.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from array import array
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote, unquote

from . import __version__
from . import geometry as base
from ._options import HelpFormatter, add_geometry_options
from ._outputs import OutputConflict, check_outputs
from .pyg4ometry_backend import Pyg4ometrySceneBuilder
from .server import default_output

_COMPONENT_TYPE_FLOAT = 5126
_TARGET_ARRAY_BUFFER = 34962
_MODE_TRIANGLES = 4

# In asset.extras of a .gltf file without meshes: the .bin file that the export
# before it left behind, so that the next one may replace it.
_UNUSED_BUFFER = "unusedBuffer"

_GLB_VERSION = 2
_GLB_CHUNK_TYPE_JSON = b"JSON"
_GLB_CHUNK_TYPE_BIN = b"BIN\x00"


class _Placement:
    """One placement: its future glTF node. The mesh is set later, and only
    for a volume that is drawn."""

    __slots__ = ("name", "parent", "matrix", "volume")

    def __init__(self, name: str, parent: int, matrix: base.Mat4 | None) -> None:
        self.name = name
        self.parent = parent
        self.matrix = matrix
        self.volume: base.VolumeDef | None = None


class GltfMixin(base.GDMLSceneBuilder):
    """Records each placement's local transform and the volume it draws, which
    traverse()/place_physvols() already compute and discard after folding them
    into the cumulative world matrix the other exporters use. build_gltf()
    turns the records into nodes afterward.

    Siblings may share a name and so a path, so placements are numbered in
    traversal order. That order is depth-first and a path is longer than its
    parent's, so the latest placement at a path is the one being traversed.

    The base class is declared for mypy, as in HierarchyMixin."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._placements: list[_Placement] = []
        self._latest: dict[str, int] = {}
        self.total_objects = 0
        self.total_vertices = 0

    def _record(self, path: str, placement: _Placement) -> None:
        self._latest[path] = len(self._placements)
        self._placements.append(placement)

    def _on_placement(
        self, path: str, parent_path: str, local_matrix: base.Mat4, is_assembly: bool
    ) -> None:
        name = path[len(parent_path) + 1 :]
        self._record(path, _Placement(name, self._latest[parent_path], local_matrix))

    def _on_volume(self, path: str, volume: base.VolumeDef, render: bool) -> None:
        if not self._placements:
            self._record(path, _Placement(path, -1, None))  # the world

    def add_volume(self, volume: base.VolumeDef, matrix: base.Mat4, path: str) -> None:
        """Count the object against the caps and mark its node as drawn. The
        mesh is shared, so no world-space copy is made of it."""
        tris, _kind = self.solid_mesh(volume.solid)
        vertices = len(tris) * 3
        if not tris or not self._admit_object(
            path, vertices, self.total_objects, self.total_vertices
        ):
            return
        self.total_objects += 1
        self.total_vertices += vertices
        self._placements[self._latest[path]].volume = volume


class GltfGDMLSceneBuilder(GltfMixin, base.GDMLSceneBuilder):
    pass


class GltfPyg4ometrySceneBuilder(GltfMixin, Pyg4ometrySceneBuilder):
    pass


GltfBuilder = GltfGDMLSceneBuilder | GltfPyg4ometrySceneBuilder


def _flatten_matrix(m: base.Mat4) -> list[float]:
    """Row-major Mat4 -> glTF's required flat column-major 16-float array,
    converting this project's millimetres to glTF's metres in the
    translation column only (rotation/scale are dimensionless)."""
    return [
        m[0][0],
        m[1][0],
        m[2][0],
        0.0,
        m[0][1],
        m[1][1],
        m[2][1],
        0.0,
        m[0][2],
        m[1][2],
        m[2][2],
        0.0,
        m[0][3] * 0.001,
        m[1][3] * 0.001,
        m[2][3] * 0.001,
        1.0,
    ]


class _GltfDocument:
    """Accumulates the glTF JSON structure and its single binary buffer."""

    def __init__(self) -> None:
        self.nodes: list[dict[str, object]] = []
        self.meshes: list[dict[str, object]] = []
        self.materials: list[dict[str, object]] = []
        self.accessors: list[dict[str, object]] = []
        self.buffer_views: list[dict[str, object]] = []
        self.buffer = bytearray()
        self._position_accessors: dict[str, int] = {}
        self._mesh_indices: dict[tuple[str, str], int] = {}
        self._material_indices: dict[str, int] = {}

    def _add_buffer_view(self, data: bytes, target: int) -> int:
        offset = len(self.buffer)
        self.buffer.extend(data)
        while len(self.buffer) % 4:
            self.buffer.append(0)
        index = len(self.buffer_views)
        self.buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": offset,
                "byteLength": len(data),
                "target": target,
            }
        )
        return index

    def _position_accessor(self, builder: GltfBuilder, solid_ref: str) -> int | None:
        """The POSITION accessor for one solid's local-space mesh, in
        metres; shared by every (solid, material) mesh built from it, so
        repeated logical shapes never duplicate vertex bytes."""
        if solid_ref in self._position_accessors:
            return self._position_accessors[solid_ref]
        tris, _kind = builder.solid_mesh(solid_ref)
        if not tris:
            return None
        flat = array("f")
        mins = [math.inf, math.inf, math.inf]
        maxs = [-math.inf, -math.inf, -math.inf]
        for triangle in tris:
            for point in triangle:
                scaled = (point[0] * 0.001, point[1] * 0.001, point[2] * 0.001)
                flat.extend(scaled)
                for axis in range(3):
                    mins[axis] = min(mins[axis], scaled[axis])
                    maxs[axis] = max(maxs[axis], scaled[axis])
        view_index = self._add_buffer_view(
            base.little_endian_bytes(flat), _TARGET_ARRAY_BUFFER
        )
        index = len(self.accessors)
        self.accessors.append(
            {
                "bufferView": view_index,
                "componentType": _COMPONENT_TYPE_FLOAT,
                "count": len(flat) // 3,
                "type": "VEC3",
                "min": mins,
                "max": maxs,
            }
        )
        self._position_accessors[solid_ref] = index
        return index

    def _material_index(self, material_name: str) -> int:
        if material_name in self._material_indices:
            return self._material_indices[material_name]
        r, g, b, a = base.color_for_material(material_name)
        material: dict[str, object] = {
            "name": material_name,
            "pbrMetallicRoughness": {
                "baseColorFactor": [r / 255, g / 255, b / 255, a / 255],
                "metallicFactor": 0.0,
                "roughnessFactor": 1.0,
            },
            # A GDML <scale> reflection flips triangle winding with no
            # compensating normal (none are emitted); without this, most
            # viewers back-face-cull or badly light a mirrored mesh.
            "doubleSided": True,
        }
        if a < 255:
            material["alphaMode"] = "BLEND"
        index = len(self.materials)
        self.materials.append(material)
        self._material_indices[material_name] = index
        return index

    def get_or_create_mesh(
        self, builder: GltfBuilder, solid_ref: str, material_name: str
    ) -> int | None:
        key = (solid_ref, material_name)
        if key in self._mesh_indices:
            return self._mesh_indices[key]
        accessor_index = self._position_accessor(builder, solid_ref)
        if accessor_index is None:
            return None
        material_index = self._material_index(material_name)
        index = len(self.meshes)
        self.meshes.append(
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": accessor_index},
                        "material": material_index,
                        "mode": _MODE_TRIANGLES,
                    }
                ]
            }
        )
        self._mesh_indices[key] = index
        return index

    def to_json(self, root_node_index: int, buffer_uri: str | None = None) -> dict:
        document: dict[str, object] = {
            "asset": {"version": "2.0", "generator": "gdml-inspector"},
            "scene": 0,
            "scenes": [{"nodes": [root_node_index]}],
            "nodes": self.nodes,
        }
        if not self.meshes:
            return document  # glTF allows neither empty lists nor empty buffers
        buffer: dict[str, object] = {"byteLength": len(self.buffer)}
        if buffer_uri is not None:
            buffer["uri"] = buffer_uri
        return document | {
            "meshes": self.meshes,
            "materials": self.materials,
            "accessors": self.accessors,
            "bufferViews": self.buffer_views,
            "buffers": [buffer],
        }


def build_gltf(builder: GltfBuilder) -> tuple[dict, bytes]:
    """Parse, walk, and assemble a glTF document from a GltfGDMLSceneBuilder
    or GltfPyg4ometrySceneBuilder instance. Drives traverse() directly
    (not build()): the flat world-space accumulation the other exporters
    need is not made here, and traverse()'s existing budget/cycle/depth/
    diagnostic logic already does everything this needs by calling into it,
    via the no-op-by-default _on_placement()/_on_volume() hooks this
    builder overrides."""
    builder.parse()
    world_volume = builder.volumes.get(builder.world)
    if world_volume is None:
        raise ValueError(f"World volume {builder.world!r} was not found.")
    builder.traverse(world_volume, base.identity(), builder.world)

    doc = _GltfDocument()
    for index, placement in enumerate(builder._placements):
        node: dict[str, object] = {"name": placement.name}
        volume = placement.volume
        if volume is not None:
            mesh_index = doc.get_or_create_mesh(builder, volume.solid, volume.material)
            if mesh_index is not None:
                node["mesh"] = mesh_index
        doc.nodes.append(node)
        if placement.matrix is not None:
            node["matrix"] = _flatten_matrix(placement.matrix)
            children = doc.nodes[placement.parent].setdefault("children", [])
            cast(list, children).append(index)

    return doc.to_json(0), bytes(doc.buffer)


def _pad(data: bytes, pad_byte: bytes) -> bytes:
    remainder = len(data) % 4
    if remainder:
        data = data + pad_byte * (4 - remainder)
    return data


def write_glb(gltf_json: dict, binary_data: bytes, path: Path) -> None:
    json_bytes = _pad(
        json.dumps(gltf_json, separators=(",", ":")).encode("utf-8"), b" "
    )
    bin_bytes = _pad(binary_data, b"\x00")
    total_length = 12 + 8 + len(json_bytes)
    if bin_bytes:
        total_length += 8 + len(bin_bytes)
    with path.open("wb") as handle:
        handle.write(struct.pack("<4sII", b"glTF", _GLB_VERSION, total_length))
        handle.write(struct.pack("<I4s", len(json_bytes), _GLB_CHUNK_TYPE_JSON))
        handle.write(json_bytes)
        if bin_bytes:
            handle.write(struct.pack("<I4s", len(bin_bytes), _GLB_CHUNK_TYPE_BIN))
            handle.write(bin_bytes)


def write_gltf_external(gltf_json: dict, binary_data: bytes, path: Path) -> None:
    document = dict(gltf_json)
    if binary_data:
        bin_path = path.with_suffix(".bin")
        bin_path.write_bytes(binary_data)
        document["buffers"] = [
            {"byteLength": len(binary_data), "uri": quote(bin_path.name)}
        ]
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")


def _bin_files(path: Path) -> list[object]:
    """What the .gltf file at ``path``, if there is one, says about the files with
    its binary data: its buffers, and a file that it no longer uses."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(document, dict):
        return []
    buffers = document.get("buffers")
    entries = list(buffers) if isinstance(buffers, list) else []
    asset = document.get("asset")
    extras = asset.get("extras") if isinstance(asset, dict) else None
    if isinstance(extras, dict):
        entries.append(extras.get(_UNUSED_BUFFER))
    return entries


def previous_bin_file(path: Path) -> dict[str, object] | None:
    """The .bin file beside ``path`` as its name and size, or None if there is none.
    Raise OutputConflict if it is not the one that a previous export to ``path``
    recorded in the .gltf file."""
    bin_path = path.with_suffix(".bin")
    if not bin_path.exists():
        return None
    size = bin_path.stat().st_size
    for entry in _bin_files(path):
        if isinstance(entry, dict) and entry.get("byteLength") == size:
            uri = entry.get("uri")
            if isinstance(uri, str) and unquote(uri) == bin_path.name:
                return {"byteLength": size, "uri": quote(bin_path.name)}
    raise OutputConflict(
        f"{path.name} needs a second file, {bin_path}, but that exists and is not "
        "from a previous export to the same place, or has been changed since. Choose "
        "another --out name, or remove the file if you do not need it; nothing was "
        "written."
    )


def output_path(text: str) -> Path:
    path = Path(text)
    if path.suffix.lower() not in (".glb", ".gltf"):
        raise argparse.ArgumentTypeError(f"{text!r} does not end in .glb or .gltf")
    return path


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gdml-inspector --gltf",
        description="Export GDML geometry to glTF 2.0 (.gltf + .bin) or GLB (.glb).",
        formatter_class=HelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument("gdml", type=Path, help="Input GDML file")
    parser.add_argument(
        "--out",
        type=output_path,
        default=None,
        help="Output path; .glb is one file, .gltf writes a .bin file beside it "
        "(default: a new private folder in the temporary directory)",
    )
    add_geometry_options(parser)
    parser.add_argument(
        "--redact-paths",
        action="store_true",
        help="Accepted as in the other exports; the glTF files and the report "
        "never contain the path of the GDML file",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Write the structured diagnostics list as JSON to this path",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not args.gdml.is_file():
        print(f"GDML file not found: {args.gdml}", file=sys.stderr)
        return 2

    output = args.out or default_output(f"{args.gdml.stem}.gdml_model.glb")
    output = output.resolve()

    def prepare_output() -> None:
        external = output.suffix.lower() == ".gltf"
        check_outputs(
            [
                ("--out", output),
                (
                    "the .bin file of --out",
                    output.with_suffix(".bin") if external else None,
                ),
                ("--report", args.report),
            ],
            [("the input file", args.gdml)],
            builder.referenced,
        )
        if external:
            previous_bin_file(output)
        output.parent.mkdir(parents=True, exist_ok=True)

    builder_cls: type[GltfGDMLSceneBuilder] | type[GltfPyg4ometrySceneBuilder] = (
        GltfGDMLSceneBuilder
    )
    if args.backend == "pyg4ometry":
        try:
            import pyg4ometry  # noqa: F401
        except ModuleNotFoundError:
            print(
                "pyg4ometry is not installed in this Python environment. "
                "Install it or rerun with --backend python.",
                file=sys.stderr,
            )
            return 3
        builder_cls = GltfPyg4ometrySceneBuilder
        print("Using pyg4ometry backend for solid tessellation.")

    builder = builder_cls(
        args.gdml,
        quality=args.quality,
        include_containers=args.include_containers,
        include_world=args.include_world,
        max_objects=args.max_objects,
        max_vertices=args.max_vertices,
    )
    builder.on_parsed = prepare_output
    gltf_json, binary_data = build_gltf(builder)

    if output.suffix.lower() == ".gltf":
        # Checked again, because building can take long.
        unused = previous_bin_file(output)
        if unused is not None and not binary_data:
            gltf_json["asset"]["extras"] = {_UNUSED_BUFFER: unused}
            print(f"{output.with_suffix('.bin')} is no longer used")
        write_gltf_external(gltf_json, binary_data, output)
    else:
        write_glb(gltf_json, binary_data, output)
    print(f"Wrote {output}")
    print(
        f"Nodes: {len(gltf_json['nodes']):,}  Meshes: {len(gltf_json.get('meshes', [])):,}  "
        f"Binary: {len(binary_data) / 1024:.1f} KiB"
    )
    for line in base.format_completeness(builder.completeness()):
        print(line)

    warnings = base.format_warnings(builder.scene.diagnostics)
    if warnings:
        print("Warnings:")
        for item in warnings[:8]:
            print(f"  - {item}")
        if len(warnings) > 8:
            print(f"  - ... {len(warnings) - 8} more")

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(base.diagnostics_list(builder.scene.diagnostics), indent=2),
            encoding="utf-8",
        )
        print(f"Wrote diagnostics report {args.report}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
