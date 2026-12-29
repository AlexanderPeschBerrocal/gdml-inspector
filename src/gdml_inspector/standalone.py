"""Single-file HTML export and command-line interface."""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

from . import __version__
from ._assets import embed_script, read_asset, render_template, write_page
from ._options import (
    HelpFormatter,
    add_geometry_options,
    add_serve_options,
    explicit_options,
    warn_ignored_with,
    warn_without_partner,
)
from ._outputs import check_outputs
from .geometry import (
    DIAGNOSTIC_CATEGORIES,
    DIAGNOSTIC_SEVERITIES,
    STRICT_EXIT_CODE,
    SceneDict,
    SolidInfo,
    diagnostics_matching,
    format_completeness,
)
from .hierarchy import (
    HierarchyGDMLSceneBuilder,
    HierarchyNodeDict,
    HierarchyPyg4ometrySceneBuilder,
)
from .pyg4ometry_backend import debug_pyg4ometry_mesh
from .server import default_output, serve_file
from .viewstate import load_view_state, stale_warning


def render_viewer(
    title: str, scene_js: str, hierarchy_js: str, solids_js: str, view_state_js: str
) -> str:
    """The standalone viewer with its data given as JavaScript expressions:
    embedded JSON for a single-file export, or a lookup in the parent page
    for the --compare panes."""
    return render_template(
        "standalone.html",
        {
            "CLIPPING_JS": read_asset("clipping.js"),
            "CAMERA_JS": read_asset("camera.js"),
            "NAVIGATION_JS": read_asset("navigation.js"),
            "ETA_JS": read_asset("eta.js"),
            "SHADING_JS": read_asset("shading.js"),
            "SCREENSHOT_JS": read_asset("screenshot.js"),
            "OIT_JS": read_asset("oit.js"),
            "PICKING_JS": read_asset("picking.js"),
            "FILTERS_JS": read_asset("filters.js"),
            "APPEARANCE_JS": read_asset("appearance.js"),
            "PRESENTATION_JS": read_asset("presentation.js"),
            "TREE_JS": read_asset("tree.js"),
            "INSPECTOR_JS": read_asset("inspector.js"),
            "COMMON_JS": read_asset("common.js"),
            "VIEWSTATE_JS": read_asset("viewstate.js"),
            "TITLE": html.escape(title),
            "SCENE": scene_js,
            "HIERARCHY": hierarchy_js,
            "SOLIDS": solids_js,
            "VIEW_STATE": view_state_js,
        },
    )


def render_html(
    scene: SceneDict,
    hierarchy: list[HierarchyNodeDict],
    solids: dict[str, SolidInfo],
    view_state: dict[str, object] | None = None,
) -> str:
    return render_viewer(
        Path(scene["meta"]["source"]).name,
        embed_script(scene),
        embed_script(hierarchy),
        embed_script(solids),
        embed_script(view_state),
    )


def write_html(
    scene: SceneDict,
    hierarchy: list[HierarchyNodeDict],
    solids: dict[str, SolidInfo],
    output: Path,
    view_state: dict[str, object] | None = None,
) -> None:
    write_page(
        render_html(scene, hierarchy, solids, view_state),
        output,
        "Use --lazy, or lower --max-vertices, --max-objects or --quality.",
    )


def builder_class(
    backend: str,
) -> type[HierarchyGDMLSceneBuilder] | type[HierarchyPyg4ometrySceneBuilder] | None:
    """The viewer builder for ``--backend``, or None (after saying why) when
    pyg4ometry was requested but is not installed."""
    if backend != "pyg4ometry":
        return HierarchyGDMLSceneBuilder
    try:
        import pyg4ometry  # noqa: F401
    except ModuleNotFoundError:
        print(
            "pyg4ometry is not installed in this Python environment. "
            "Install it or rerun with --backend python.",
            file=sys.stderr,
        )
        return None
    print("Using pyg4ometry backend for solid tessellation.")
    return HierarchyPyg4ometrySceneBuilder


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gdml-inspector",
        description="GDML Inspector: build a standalone HTML/WebGL geometry viewer.",
        formatter_class=HelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--lazy",
        action="store_true",
        help="Export a lazy-loading viewer instead; use --lazy --help for its options",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Compare two GDML files instead; use --diff --help for its options",
    )
    parser.add_argument(
        "--gltf",
        action="store_true",
        help="Export glTF/GLB instead; use --gltf --help for its options",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Show two GDML files side by side instead; use --compare --help "
        "for its options",
    )
    parser.add_argument("gdml", type=Path, help="Input GDML file")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output HTML path (default: a new private folder in the temporary "
        "directory)",
    )
    add_geometry_options(parser)
    parser.add_argument(
        "--view-state",
        type=Path,
        default=None,
        metavar="FILE.view.json",
        help="Embed a saved view (the viewer's Save view button) as the "
        "initial camera, filters, selection, clipping and theme",
    )
    parser.add_argument(
        "--redact-paths",
        action="store_true",
        help="Omit the absolute source path from the HTML (the filename and "
        "sha256 digest are kept); with the same explicit options and input the "
        "output is then byte-for-byte reproducible",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=f"Exit {STRICT_EXIT_CODE} on any error-severity "
        "diagnostic, or one matching --fail-on",
    )
    parser.add_argument(
        "--fail-on",
        action="append",
        default=[],
        choices=sorted({*DIAGNOSTIC_SEVERITIES, *DIAGNOSTIC_CATEGORIES}),
        metavar="SEVERITY_OR_CATEGORY",
        help="With --strict, also fail on this diagnostic severity or "
        "category; repeatable. Errors always fail.",
    )
    parser.add_argument(
        "--report-format",
        choices=("diagnostics", "full"),
        default="diagnostics",
        help="Choose the legacy diagnostics list or a full report including completeness and provenance.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Write the selected JSON report to this path",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Parse and report diagnostics without writing the HTML viewer",
    )
    parser.add_argument(
        "--debug-pyg4ometry-mesh",
        action="store_true",
        help="Print pyg4ometry mesh internals for one solid and exit.",
    )
    parser.add_argument(
        "--debug-solid",
        default=None,
        help="Solid name to inspect with --debug-pyg4ometry-mesh.",
    )
    add_serve_options(parser)
    args = parser.parse_args(argv)
    given = explicit_options(parser, argv, args)
    warn_without_partner(
        given,
        [
            ("fail_on", "strict"),
            ("report_format", "report"),
            ("debug_solid", "debug_pyg4ometry_mesh"),
            ("port", "serve"),
            ("no_browser", "serve"),
        ],
    )
    warn_ignored_with(given, "validate_only", ["serve"])
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not args.gdml.is_file():
        print(f"GDML file not found: {args.gdml}", file=sys.stderr)
        return 2
    if args.debug_pyg4ometry_mesh:
        return debug_pyg4ometry_mesh(args.gdml, args.debug_solid)

    view_state = None
    if args.view_state is not None:
        try:
            view_state = load_view_state(args.view_state)
        except ValueError as exc:
            print(f"gdml-inspector: --view-state: {exc}", file=sys.stderr)
            return 2

    builder_cls = builder_class(args.backend)
    if builder_cls is None:
        return 3
    default_name = f"{args.gdml.stem}.gdml_viewer.html"
    # --validate-only writes no page, so it needs no folder: the path is unused.
    output = args.out or (
        args.gdml.with_name(default_name)
        if args.validate_only
        else default_output(default_name)
    )
    output = output.resolve()

    def prepare_output() -> None:
        check_outputs(
            [
                ("--out", None if args.validate_only else output),
                ("--report", args.report),
            ],
            [("the input file", args.gdml), ("the --view-state file", args.view_state)],
            builder.referenced,
        )
        output.parent.mkdir(parents=True, exist_ok=True)

    builder = builder_cls(
        args.gdml,
        quality=args.quality,
        include_containers=args.include_containers,
        include_world=args.include_world,
        max_objects=args.max_objects,
        max_vertices=args.max_vertices,
    )
    builder.redact_paths = args.redact_paths
    builder.on_parsed = prepare_output
    scene = builder.build()
    meta = scene["meta"]
    if args.validate_only:
        print(f"Validated {args.gdml}; not writing a viewer (--validate-only).")
    else:
        if view_state is not None:
            digest = str(builder.provenance()["input"]["sha256"])  # type: ignore[index]
            note = stale_warning(view_state, digest)
            if note:
                print(f"Warning: {note}.", file=sys.stderr)
        write_html(
            scene,
            builder.hierarchy_nodes(),
            builder.solids_table(),
            output,
            view_state,
        )
        print(f"Wrote {output}")
    print(
        f"Objects: {meta['objects']:,}  Triangles: {meta['triangles']:,}  Vertices: {meta['vertices']:,}"
    )
    for line in format_completeness(meta["completeness"]):
        print(line)
    warnings = meta["warnings"]
    if warnings:
        print("Warnings:")
        for warning in warnings[:8]:
            print(f"  - {warning}")
        if len(warnings) > 8:
            print(f"  - ... {len(warnings) - 8} more")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(
                {
                    "diagnostics": meta["diagnostics"],
                    "completeness": meta["completeness"],
                    "provenance": meta["provenance"],
                }
                if args.report_format == "full"
                else meta["diagnostics"],
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"Wrote diagnostics report {args.report}")
    if args.strict:
        fail_on = {"error", *args.fail_on}
        blocking = diagnostics_matching(meta["diagnostics"], fail_on)
        if blocking:
            print(
                f"Strict validation failed: {len(blocking)} diagnostic(s) match "
                f"{sorted(fail_on)}.",
                file=sys.stderr,
            )
            for diagnostic in blocking[:8]:
                print(f"  - {diagnostic['message']}", file=sys.stderr)
            return STRICT_EXIT_CODE
    if args.validate_only:
        return 0
    if args.serve:
        serve_file(output, args.port, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
