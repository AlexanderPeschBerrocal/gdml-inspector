"""The check, before anything is written, that no output replaces a file that is
read or another output."""

from __future__ import annotations

import stat
from collections.abc import Hashable, Iterable
from pathlib import Path

# What a file is to the user (an option, "the input file"), and where it is.
Named = tuple[str, Path]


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
) -> None:
    """Raise OutputConflict if an output is the same file as one of the inputs,
    a file that they refer to (``references``) or an output with another name.
    Options that were not given (None) are skipped."""
    used: dict[Hashable, Named] = {}
    read = [*inputs, *(("a file that the input refers to", p) for p in references)]
    for name, path in read:
        if path is not None:
            for key in _identities(path):
                used.setdefault(key, (name, path))
    for name, path in outputs:
        if path is None:
            continue
        for key in _identities(path):
            other, other_path = used.setdefault(key, (name, path))
            if other != name:
                raise OutputConflict(
                    f"{name} ({path}) would overwrite {other} ({other_path}). "
                    "Choose another path; nothing was written."
                )
