"""The check, before anything is written, that no output replaces a file that is
read or another output."""

from __future__ import annotations

import stat
from collections.abc import Hashable, Iterable
from pathlib import Path

# What a file is to the user (an option, "the input file"), and where it is.
Named = tuple[str, Path]

_ADVICE = "Choose another path; nothing was written."


class OutputConflict(Exception):
    """An output path that cannot be used. The command line exits with code 2."""


def _identities(path: Path) -> list[Hashable]:
    """Keys that two paths share if they lead to the same file: the path without
    symlinks, also for a file that does not exist yet, and the file's number for
    hard links. Devices and pipes, such as /dev/null, have none."""
    resolved = path.resolve()
    try:
        info = resolved.stat()
    except OSError:
        return [resolved]
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        return []
    return [resolved, (info.st_dev, info.st_ino)] if info.st_ino else [resolved]


def check_outputs(
    outputs: Iterable[tuple[str, Path | None]],
    inputs: Iterable[tuple[str, Path | None]],
    references: Iterable[Path] = (),
    folders: Iterable[Named] = (),
) -> None:
    """Raise OutputConflict if an output is the same file as one of the inputs,
    a file that they refer to (``references``) or an output with another name, if
    it is an existing GDML file, or if a file would have to be a folder or the
    other way round. ``folders`` are outputs that are folders, so other outputs can
    be inside them. Options that were not given (None) are skipped."""
    used: dict[Hashable, Named] = {}
    read = [*inputs, *(("a file that the input refers to", p) for p in references)]
    for name, path in read:
        if path is not None:
            for key in _identities(path):
                used.setdefault(key, (name, path))
    files = [(name, path) for name, path in outputs if path is not None]
    for name, path in [*files, *folders]:
        for key in _identities(path):
            other, other_path = used.setdefault(key, (name, path))
            if other != name:
                raise OutputConflict(
                    f"{name} ({path}) would overwrite {other} ({other_path}). {_ADVICE}"
                )
    for name, path in folders:
        if (path.exists() or path.is_symlink()) and not path.is_dir():
            raise OutputConflict(
                f"{name} ({path}) cannot be written: it is a file, not a folder. "
                f"{_ADVICE}"
            )
    written = {path.resolve(): (name, path) for name, path in files}
    for name, path in files:
        if path.is_dir():
            raise OutputConflict(f"{name} ({path}) is a folder. {_ADVICE}")
        # Other files of the geometry may be unknown, because the file that refers
        # to them could not be read.
        suffixes = {path.suffix.lower(), path.resolve().suffix.lower()}
        if ".gdml" in suffixes and path.is_file():
            raise OutputConflict(
                f"{name} ({path}) would overwrite a GDML file. {_ADVICE}"
            )
        for parent in path.resolve().parents:
            if parent in written:
                other, other_path = written[parent]
                raise OutputConflict(
                    f"{name} ({path}) needs a folder at the path of {other} "
                    f"({other_path}). {_ADVICE}"
                )
            if parent.exists():
                if not parent.is_dir():
                    raise OutputConflict(
                        f"{name} ({path}) cannot be written: {parent} is a file, not "
                        f"a folder. {_ADVICE}"
                    )
                break
