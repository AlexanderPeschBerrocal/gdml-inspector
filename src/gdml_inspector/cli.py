"""Installed command-line entry points for both viewer modes."""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from xml.etree.ElementTree import ParseError

from . import compare, diff, gltf, lazy, standalone
from ._outputs import OutputConflict
from .server import cleans_default_folders

MODES = {
    "--gltf": gltf.main,
    "--compare": compare.main,
    "--diff": diff.main,
    "--lazy": lazy.main,
}


@cleans_default_folders
def _run(
    command: Callable[[Sequence[str] | None], int],
    argv: Sequence[str],
    failure: int = 1,
) -> int:
    try:
        return command(argv)
    except KeyboardInterrupt:
        return 130
    except OutputConflict as exc:
        print(f"gdml-inspector: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, ParseError, RecursionError) as exc:
        print(f"gdml-inspector: {exc}", file=sys.stderr)
        return failure


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    options_end = args.index("--") if "--" in args else len(args)
    modes = [mode for mode in MODES if mode in args[:options_end]]
    if len(modes) > 1:
        print(
            f"gdml-inspector: {' and '.join(modes)} cannot be combined",
            file=sys.stderr,
        )
        return 2
    if modes:
        args.remove(modes[0])
        # --diff returns 1 when it finds differences, so not for a failure too.
        return _run(MODES[modes[0]], args, 2 if modes[0] == "--diff" else 1)
    return _run(standalone.main, args)


def lazy_main(argv: Sequence[str] | None = None) -> int:
    return _run(lazy.main, list(sys.argv[1:] if argv is None else argv))
