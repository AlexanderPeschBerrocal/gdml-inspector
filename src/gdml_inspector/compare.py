"""Side-by-side comparison page: two standalone viewers, linked cameras and
the semantic diff's changes (issues #85 and #86).

Each pane is an ordinary standalone viewer in its own frame, so every viewer
control works unchanged and independently. The page adds:

- *Link cameras*: whichever pane the user navigates reports its camera and
  the page hands it to the other one (see the camera-link block in
  standalone.html). Cameras are copied whole -- target, distance,
  orientation and projection -- so both panes show the same region of the
  shared detector frame.
- The ``--diff`` report of the same two files: a searchable change list with
  before/after details, status colours in both panes, and selection that
  highlights and frames a change's placements on each side.
- An overlay view: both geometries in one viewer (assets/overlay.js).

The page carries each file's scene once, as JSON; the viewers read it from
the page instead of embedding a copy, and the overlay is assembled from the
same two scenes in the browser.
"""

from __future__ import annotations

import argparse
import html
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from . import __version__
from . import geometry as base
from ._assets import embed_json, embed_script, read_asset, render_template, write_page
from .diff import DEFAULT_RELATIVE_TOLERANCE, DEFAULT_TOLERANCE, build_report
from .geometry import BACKEND_HELP, BACKENDS, QUALITY_SEGMENTS
from .hierarchy import HierarchyNodeDict
from .semantic import build_model
from .server import default_output, serve_file
from .standalone import builder_class, render_viewer

Box = list[float]


def _union(boxes: list[Box]) -> Box | None:
    if not boxes:
        return None
    return [
        *(min(b[i] for b in boxes) for i in range(3)),
        *(max(b[i] for b in boxes) for i in range(3, 6)),
    ]


def change_items(
    report: dict[str, object],
    boxes_a: dict[str, Box],
    boxes_b: dict[str, Box],
) -> list[dict[str, object]]:
    """One list entry per added, removed, changed, ambiguous or uncomparable
    placement (group), with the paths to select on each side and the union
    of their drawn bounds there (None where nothing is drawn: absent on that
    side, a container, or beyond the export's budget)."""
    items: list[dict[str, object]] = []

    def add(status: str, paths_a: list[str], paths_b: list[str], detail: dict) -> None:
        path = paths_a[0] if paths_a else paths_b[0]
        items.append(
            {
                "status": status,
                "path": base.semantic_path(path),
                "pathsA": paths_a,
                "pathsB": paths_b,
                "boxA": _union([boxes_a[p] for p in paths_a if p in boxes_a]),
                "boxB": _union([boxes_b[p] for p in paths_b if p in boxes_b]),
                "detail": detail,
            }
        )

    for entry in cast(list[dict], report["added"]):
        add("added", [], [entry["path"]], entry)
    for entry in cast(list[dict], report["removed"]):
        add("removed", [entry["path"]], [], entry)
    for entry in cast(list[dict], report["changed"]):
        add("changed", [entry["pathA"]], [entry["pathB"]], entry)
    for entry in cast(list[dict], report["uncomparable"]):
        add("uncomparable", [entry["pathA"]], [entry["pathB"]], entry)
    for entry in cast(list[dict], report["ambiguous"]):
        add("ambiguous", entry["pathsA"], entry["pathsB"], entry)
    return items


# The --compare panes read their data from the page (compareInput in
# compare.html), keyed by their frame's id.
PANE_INPUT = "window.parent.compareInput(window.frameElement.id)"


def pane_input(
    scene: base.SceneDict,
    hierarchy: list[HierarchyNodeDict],
    solids: dict[str, base.SolidInfo],
) -> dict[str, object]:
    return {"scene": scene, "hierarchy": hierarchy, "solids": solids}


def render_compare_page(
    input_a: dict[str, object],
    input_b: dict[str, object],
    label_a: str,
    label_b: str,
    report: dict[str, object],
    items: list[dict[str, object]],
) -> str:
    summary = {
        key: report[key]
        for key in (
            "digestA",
            "digestB",
            "summary",
            "complete",
            "limitations",
            "tolerances",
            "units",
            "coverage",
        )
    }
    return render_template(
        "compare.html",
        {
            "TITLE": html.escape(f"{label_a} vs {label_b}"),
            "LABEL_A": html.escape(label_a),
            "LABEL_B": html.escape(label_b),
            "PANE_HTML": embed_script(
                render_viewer(
                    "comparison pane",
                    f"{PANE_INPUT}.scene",
                    f"{PANE_INPUT}.hierarchy",
                    f"{PANE_INPUT}.solids",
                    "null",
                )
            ),
            "LABELS": embed_script({"a": label_a, "b": label_b}),
            "INPUT_A": embed_json(input_a),
            "INPUT_B": embed_json(input_b),
            "OVERLAY_JS": read_asset("overlay.js"),
            "REPORT": embed_script(summary),
            "CHANGES": embed_script(items),
        },
    )


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gdml-inspector --compare",
        description="Show two GDML files side by side in one HTML page, with "
        "an optional camera link between the two viewers.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument("gdml_a", type=Path, metavar="A.gdml")
    parser.add_argument("gdml_b", type=Path, metavar="B.gdml")
    parser.add_argument("--out", type=Path, default=None, help="Output HTML path")
    parser.add_argument(
        "--backend", choices=BACKENDS, default="python", help=BACKEND_HELP
    )
    parser.add_argument("--quality", choices=sorted(QUALITY_SEGMENTS), default="medium")
    parser.add_argument(
        "--include-containers",
        action="store_true",
        help="Draw container volumes too, except the world",
    )
    parser.add_argument(
        "--include-world", action="store_true", help="Draw the world volume"
    )
    parser.add_argument(
        "--max-objects", type=int, default=100_000, help="Per file, as for a viewer"
    )
    parser.add_argument(
        "--max-vertices", type=int, default=5_000_000, help="Per file, as for a viewer"
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE,
        help="As for --diff: largest length difference (mm) treated as unchanged",
    )
    parser.add_argument("--angle-tolerance", type=float, default=None)
    parser.add_argument(
        "--relative-tolerance", type=float, default=DEFAULT_RELATIVE_TOLERANCE
    )
    parser.add_argument(
        "--redact-paths",
        action="store_true",
        help="Omit the absolute source paths from the HTML",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve the page on localhost after writing it",
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not open a browser with --serve"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    for label, path in (("A", args.gdml_a), ("B", args.gdml_b)):
        if not path.is_file():
            print(f"GDML file {label} not found: {path}", file=sys.stderr)
            return 2
    builder_cls = builder_class(args.backend)
    if builder_cls is None:
        return 3

    inputs: list[dict[str, object]] = []
    boxes: list[dict[str, Box]] = []
    for path in (args.gdml_a, args.gdml_b):
        builder = builder_cls(
            path,
            quality=args.quality,
            include_containers=args.include_containers,
            include_world=args.include_world,
            max_objects=args.max_objects,
            max_vertices=args.max_vertices,
        )
        builder.redact_paths = args.redact_paths
        scene = builder.build()
        inputs.append(
            pane_input(scene, builder.hierarchy_nodes(), builder.solids_table())
        )
        boxes.append({o["path"]: o["bbox"] for o in scene["objects"]})
        meta = scene["meta"]
        print(
            f"{path.name}: {meta['objects']:,} objects, {meta['triangles']:,} triangles"
        )
        for warning in meta["warnings"][:3]:
            print(f"  - {warning}")

    report = build_report(
        build_model(args.gdml_a),
        build_model(args.gdml_b),
        tolerance=args.tolerance,
        angle_tolerance=args.angle_tolerance,
        relative_tolerance=args.relative_tolerance,
    )
    items = change_items(report, boxes[0], boxes[1])
    counts = cast(dict[str, int], report["summary"])
    print(
        "Changes: "
        + ", ".join(f"{n} {k}" for k, n in counts.items() if k != "unchanged")
        + ("" if report["complete"] else " (comparison incomplete)")
    )

    label_a, label_b = args.gdml_a.name, args.gdml_b.name
    if label_a == label_b:
        label_a, label_b = f"A: {label_a}", f"B: {label_b}"
    output = (
        args.out
        or default_output(
            f"{args.gdml_a.stem}_vs_{args.gdml_b.stem}.compare.html",
            private=args.serve,
        )
    ).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    write_page(
        render_compare_page(inputs[0], inputs[1], label_a, label_b, report, items),
        output,
        "Lower --max-vertices, --max-objects or --quality.",
    )
    print(f"Wrote {output}")
    if args.serve:
        serve_file(output, args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
