"""Command-line options and checks that the export modes share."""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable, Iterable, Sequence

from .geometry import BACKEND_HELP, BACKENDS, QUALITY_SEGMENTS


class HelpFormatter(argparse.ArgumentDefaultsHelpFormatter):
    """Shows the defaults that say something, so no "(default: None)"."""

    def _get_help_string(self, action: argparse.Action) -> str | None:
        if action.default is None or action.default is False or action.default == []:
            return action.help
        return super()._get_help_string(action)


def whole_number(minimum: int, maximum: int | None = None) -> Callable[[str], int]:
    """An argparse type for integers in a range."""

    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"{text!r} is not a whole number"
            ) from None
        if value < minimum or (maximum is not None and value > maximum):
            limits = (
                f"at least {minimum}"
                if maximum is None
                else f"between {minimum} and {maximum}"
            )
            raise argparse.ArgumentTypeError(f"must be {limits}, not {value}")
        return value

    return parse


def tolerance(text: str) -> float:
    """An argparse type for a finite number that is not negative."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not (value >= 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError(
            f"must be a finite number of at least 0, not {text}"
        )
    return value


def add_geometry_options(
    parser: argparse.ArgumentParser,
    *,
    quality: str = "medium",
    max_objects: int = 100_000,
    max_vertices: int = 5_000_000,
    per_file: bool = False,
) -> None:
    """What to mesh and how finely; the same for every export."""
    scope = " (for each file)" if per_file else ""
    parser.add_argument(
        "--backend", choices=BACKENDS, default="python", help=BACKEND_HELP
    )
    parser.add_argument(
        "--quality",
        choices=list(QUALITY_SEGMENTS),
        default=quality,
        help="How finely curved surfaces are divided into flat ones",
    )
    parser.add_argument(
        "--include-containers",
        action="store_true",
        help="Draw container volumes too, except the world",
    )
    parser.add_argument(
        "--include-world", action="store_true", help="Draw the world volume"
    )
    parser.add_argument(
        "--max-objects",
        type=whole_number(0),
        default=max_objects,
        metavar="N",
        help=f"Stop drawing after this many placements{scope}",
    )
    parser.add_argument(
        "--max-vertices",
        type=whole_number(0),
        default=max_vertices,
        metavar="N",
        help=f"Stop drawing before exceeding this many vertices{scope}",
    )


def add_serve_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve the viewer on localhost after writing it",
    )
    parser.add_argument(
        "--port",
        type=whole_number(0, 65535),
        default=8765,
        metavar="N",
        help="Port for --serve; 0 picks a free one",
    )
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not open a browser with --serve"
    )


class _Unset(list):
    """Sentinel default. A list, so append-style options (--default-load)
    can still extend it; empty means "never passed"."""


def explicit_options(
    parser: argparse.ArgumentParser, argv: Sequence[str], args: argparse.Namespace
) -> set[str]:
    """The options actually given on the command line (not defaulted). Parsed a
    second time with every default of ``args`` replaced by a sentinel, since
    options carrying their own default ignore argparse's `argument_default`.
    ``parser`` cannot be used for anything else afterwards."""
    parser.set_defaults(**dict.fromkeys(vars(args), _Unset()))
    return {
        dest
        for dest, value in vars(parser.parse_args(argv)).items()
        if not (isinstance(value, _Unset) and not value)
    }


def warn(message: str) -> None:
    print(f"gdml-inspector: warning: {message}", file=sys.stderr)


def _flag(dest: str) -> str:
    return "--" + dest.replace("_", "-")


def warn_without_partner(given: set[str], pairs: Iterable[tuple[str, str]]) -> None:
    """Name every given option whose partner, without which it does nothing,
    is missing."""
    for option, partner in pairs:
        if option in given and partner not in given:
            warn(f"{_flag(option)} has no effect without {_flag(partner)}")


def warn_ignored_with(given: set[str], mode: str, options: Iterable[str]) -> None:
    """Name every given option that the given option ``mode`` switches off."""
    if mode in given:
        for option in options:
            if option in given:
                warn(f"{_flag(option)} has no effect with {_flag(mode)}")
