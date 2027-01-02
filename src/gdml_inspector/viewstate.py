"""Loading a saved view state (``--view-state FILE``) for embedding at export.

A view state is the JSON the viewers' "Save view" button writes: camera,
filters, selection, clipping and theme, keyed by placement path rather than
numeric id. Only the entries the viewers know are embedded, so that notes or
paths added to the file do not end up in an export. What the viewers would
refuse is refused here, so a bad file fails at export time instead of in the
browser. The rules are those of ``validateViewState`` in assets/viewstate.js:
change both together.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Collection
from pathlib import Path, PureWindowsPath
from typing import Any

from ._options import warn

VIEW_STATE_FORMAT = "gdml-inspector-view"
VIEW_STATE_VERSION = 1
_VIEWERS = ("standalone", "lazy")

# Returns the known part of a value. Takes the value, its name for messages and
# a list that receives the names of unknown entries.
_Check = Callable[[Any, str, list[str]], Any]


def load_view_state(path: Path) -> dict[str, object]:
    """The entries of the file that the viewers know, with a warning naming the
    others."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("format") != VIEW_STATE_FORMAT:
        raise ValueError(
            f"{path} is not a gdml-inspector view-state file (expected "
            f'"format": "{VIEW_STATE_FORMAT}"); create one with the viewer\'s '
            "Save view button."
        )
    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError(f"{path} has an invalid view-state version: {version!r}")
    if version > VIEW_STATE_VERSION:
        raise ValueError(
            f"{path} is view-state version {version}; this gdml-inspector reads "
            f"up to {VIEW_STATE_VERSION}. It was saved by a newer gdml-inspector: "
            "update it, or re-save the view with this version."
        )
    if raw.get("viewer") not in _VIEWERS:
        raise ValueError(
            f'{path}: "viewer" must be one of {_VIEWERS}, got {raw.get("viewer")!r}'
        )
    try:
        state, unknown = known_entries(raw)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    if unknown:
        more = f" and {len(unknown) - 8} more" if len(unknown) > 8 else ""
        warn(
            f"--view-state: left out entries that the viewer does not know: "
            f"{', '.join(unknown[:8])}{more}"
        )
    if "camera" in state and not _has_usable_up(state["camera"]):
        warn(
            '--view-state: "camera.up" is zero or along the line of sight; the viewer '
            "will use another up direction"
        )
    return state


def _has_usable_up(camera: Any) -> bool:
    """Whether the viewers keep the up direction, as ``usableUp`` in
    assets/camera.js, which also chooses the replacement."""
    yaw, pitch, up = camera["yaw"], camera["pitch"], camera["up"]
    largest = max(map(abs, up))
    if not largest:
        return False
    x, y, z = (v / largest for v in up)
    ex, ey, ez = (
        math.cos(pitch) * math.sin(yaw),
        math.sin(pitch),
        math.cos(pitch) * math.cos(yaw),
    )
    across = math.hypot(y * ez - z * ey, z * ex - x * ez, x * ey - y * ex)
    return across / math.hypot(x, y, z) > 1e-9


def known_entries(state: object) -> tuple[dict[str, object], list[str]]:
    """The part of a view state that the viewers know, and the names of the other
    entries. Raises ValueError, without quoting the value, if a known entry has a
    value that makes the viewers refuse the view."""
    unknown: list[str] = []
    known = _VIEW(state, "", unknown)
    return known, list(dict.fromkeys(unknown))


def _object(entries: dict[str, _Check], required: Collection[str] = ()) -> _Check:
    def check(value: Any, name: str, unknown: list[str]) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError(f'"{name}" must be an object')
        prefix = f"{name}." if name else ""
        for key in required:
            if key not in value:
                raise ValueError(f'"{prefix}{key}" is missing')
        unknown.extend(prefix + key for key in value if key not in entries)
        return {
            key: entries[key](item, prefix + key, unknown)
            for key, item in value.items()
            if key in entries
        }

    return check


def _list(entry: _Check, length: int | None = None) -> _Check:
    def check(value: Any, name: str, unknown: list[str]) -> list[object]:
        if not isinstance(value, list) or length not in (None, len(value)):
            size = "" if length is None else f" of {length} entries"
            raise ValueError(f'"{name}" must be a list{size}')
        return [entry(item, name, unknown) for item in value]

    return check


def _unique(entries: _Check, key: str) -> _Check:
    def check(value: Any, name: str, unknown: list[str]) -> Any:
        known = entries(value, name, unknown)
        if len({entry[key] for entry in known}) != len(known):
            raise ValueError(f'"{name}" must not contain the same {key} twice')
        return known

    return check


def _optional(entry: _Check) -> _Check:
    return lambda value, name, unknown: (
        None if value is None else entry(value, name, unknown)
    )


def _simple(accepts: Callable[[Any], bool], expected: str) -> _Check:
    def check(value: Any, name: str, unknown: list[str]) -> Any:
        if not accepts(value):
            raise ValueError(f'"{name}" must be {expected}')
        return value

    return check


def _one_of(*values: str) -> _Check:
    return _simple(
        lambda v: isinstance(v, str) and v in values,
        " or ".join(f'"{value}"' for value in values),
    )


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _saved_for(value: Any, name: str, unknown: list[str]) -> dict[str, object]:
    """What the view was saved for. The viewers ignore wrong values."""
    if not isinstance(value, dict):
        return {}
    known: dict[str, object] = {}
    for key, item in value.items():
        if key not in ("schemaVersion", "inputSha256", "sourceFile"):
            unknown.append(f"{name}.{key}")
        elif item is None:
            known[key] = None
        elif key == "schemaVersion":
            if _is_number(item):
                known[key] = item
        elif isinstance(item, str):
            # Save writes the file's name; an edited file may hold its path.
            known[key] = PureWindowsPath(item).name if key == "sourceFile" else item
    return known


_CLIP_PLANES = ("x-min", "x-max", "y-min", "y-max", "z-min", "z-max", "custom")
_NUMBER_START = re.compile(r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


def _clipping(value: Any, name: str, unknown: list[str]) -> dict[str, object]:
    """The viewers use a default for every wrong value here, as
    ``sanitizeClipState`` in assets/clipping.js, so those are left out."""

    def number(item: Any) -> int | float | None:
        if isinstance(item, str) and (match := _NUMBER_START.match(item)):
            item = float(match[0])  # like JavaScript's parseFloat
        return item if _is_number(item) else None

    def flag(item: Any) -> bool | None:
        return item if isinstance(item, bool) else None

    def vector(item: Any) -> list[int | float] | None:
        numbers = [number(v) for v in item] if isinstance(item, list) else []
        found = [v for v in numbers if v is not None]
        return found if len(found) == len(numbers) == 3 else None

    def pick(
        source: dict, where: str, readers: dict[str, Callable[[Any], Any]]
    ) -> dict[str, object]:
        unknown.extend(f"{where}.{key}" for key in source if key not in readers)
        read = {k: readers[k](v) for k, v in source.items() if k in readers}
        return {key: item for key, item in read.items() if item is not None}

    def planes(items: Any) -> list[dict[str, object]] | None:
        if not isinstance(items, list):
            return None
        return [
            pick(
                item,
                f"{name}.planes",
                {
                    "id": lambda v: v,
                    "enabled": flag,
                    "value": number,
                    "normal": vector,
                    "offset": number,
                },
            )
            for item in items
            if isinstance(item, dict) and item.get("id") in _CLIP_PLANES
        ]

    def phi(item: Any) -> dict[str, object] | None:
        if not isinstance(item, dict):
            return None
        return pick(
            item,
            f"{name}.phi",
            {
                "enabled": flag,
                "startDeg": number,
                "widthDeg": number,
                "mode": lambda v: v if v in ("keep", "remove") else None,
            },
        )

    if not isinstance(value, dict):
        raise ValueError(f'"{name}" must be an object')
    return pick(
        value,
        name,
        {
            "version": number,
            "unit": lambda v: v if v == "mm" else None,
            "phi": phi,
            "planes": planes,
        },
    )


_NUMBER = _simple(_is_number, "a number")
_FLAG = _simple(lambda v: isinstance(v, bool), "true or false")
_TEXT = _simple(lambda v: isinstance(v, str), "a text")
_TEXTS = _optional(_list(_TEXT))
_COLOUR = _simple(
    lambda v: isinstance(v, str) and bool(re.fullmatch("#[0-9a-fA-F]{6}", v)),
    'a colour such as "#1f77b4"',
)
_FRACTION = _simple(lambda v: _is_number(v) and 0 <= v <= 1, "a number from 0 to 1")

_VIEW = _object(
    {
        "format": _one_of(VIEW_STATE_FORMAT),
        "version": _NUMBER,
        "viewer": _one_of(*_VIEWERS),
        "savedFor": _saved_for,
        "camera": _object(
            {
                "yaw": _NUMBER,
                "pitch": _NUMBER,
                "dist": _simple(lambda v: _is_number(v) and v > 0, "a number above 0"),
                "pan": _list(_NUMBER, 2),
                "up": _list(_NUMBER, 3),
                "viewCenter": _list(_NUMBER, 3),
            },
            required=("yaw", "pitch", "dist", "pan", "up"),
        ),
        "projection": _object(
            {"type": _one_of("perspective", "orthographic"), "fovDeg": _NUMBER},
            required=("type", "fovDeg"),
        ),
        "display": _object(
            {
                "opacity": _NUMBER,
                "wireframe": _FLAG,
                "wireframeMode": _one_of("feature", "all"),
                "axes": _FLAG,
                "etaLines": _FLAG,
                "releaseHidden": _FLAG,
                "theme": _one_of("light", "dark"),
                "background": _object(
                    {"mode": _one_of("theme", "custom"), "color": _COLOUR},
                    required=("mode", "color"),
                ),
                "fill": _FLAG,
                "oit": _FLAG,
                "shading": _FLAG,
                "preset": _one_of("custom", "opaque", "translucent", "wireframe"),
            }
        ),
        "appearance": _object(
            {
                "palette": _one_of("backend", "accessible"),
                "materials": _unique(
                    _list(
                        _object(
                            {"name": _TEXT, "color": _COLOUR, "opacity": _FRACTION},
                            required=("name",),
                        )
                    ),
                    "name",
                ),
                "placements": _unique(
                    _list(
                        _object(
                            {"path": _TEXT, "opacity": _FRACTION},
                            required=("path", "opacity"),
                        )
                    ),
                    "path",
                ),
            },
            required=("palette", "materials", "placements"),
        ),
        "clipping": _clipping,
        "filters": _object(
            {
                "disabledMaterials": _TEXTS,
                "solidType": _TEXT,
                "search": _TEXT,
                "exclude": _TEXT,
                "invert": _FLAG,
            }
        ),
        "hierarchy": _object(
            {
                "hiddenPaths": _TEXTS,
                "expandedPaths": _TEXTS,
                "isolatedPath": _optional(_TEXT),
                "selectedPath": _optional(_TEXT),
                "search": _TEXT,
            }
        ),
        "layers": _object(
            {
                "selected": _list(
                    _object(
                        {"subsystem": _TEXT, "layer": _TEXT},
                        required=("subsystem", "layer"),
                    )
                )
            },
            required=("selected",),
        ),
    }
)


def stale_warning(state: dict[str, object], input_sha256: str) -> str | None:
    """A note when the view was saved for different geometry than is being
    exported; the viewer repeats it and lists any entries that no longer exist."""
    saved = state.get("savedFor")
    recorded = saved.get("inputSha256") if isinstance(saved, dict) else None
    if isinstance(recorded, str) and recorded != input_sha256:
        return (
            f"the view state was saved for different geometry (sha256 "
            f"{recorded[:12]}..., exporting {input_sha256[:12]}...); entries that "
            "no longer exist will be reported in the viewer"
        )
    return None
