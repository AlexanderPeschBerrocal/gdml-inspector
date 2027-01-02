"""Read a GDML file whose parts are kept in other files as XML entities.

``<!ENTITY parts SYSTEM "parts.xml">`` makes ``&parts;`` stand for the contents
of that file. Python's own reader does not open such files, so a file that needs
them is read again here. Only local .xml and .gdml files inside the input
directory are opened, never hidden ones or URLs, because an export can show what
is in them. External DTDs are not read.
"""

from __future__ import annotations

import hashlib
import os
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote
from xml.parsers import expat

MAX_ENTITY_DEPTH = 64
ENTITY_SUFFIXES = (".xml", ".gdml")


class Document:
    """A parsed file with the entity files it used and those it could not use."""

    def __init__(
        self, path: Path, input_directory: Path, referenced: set[Path] | None = None
    ) -> None:
        self.path = path
        # Every entity file named, readable or not. The caller's set, if given,
        # is also filled when reading fails.
        self.referenced = set() if referenced is None else referenced
        self.input_directory = input_directory
        self.files: dict[Path, str] = {}  # sha256 by path, in reading order
        self.problems: dict[str, str] = {}  # reason by entity file name
        self._builder = ET.TreeBuilder()
        self._open: list[Path] = [path.resolve()]
        try:
            self.root = ET.parse(path).getroot()
        except LookupError as exc:
            raise ET.ParseError(f"{path.name}: {exc}") from exc
        except ET.ParseError as exc:
            if not str(exc).startswith("undefined entity"):
                raise
            self.root = self._read()

    def _read(self) -> ET.Element:
        parser = expat.ParserCreate(namespace_separator="}")
        parser.buffer_text = True
        # Entities that no declaration was found for are reported by name.
        parser.UseForeignDTD(True)
        parser.StartElementHandler = self._start
        parser.EndElementHandler = lambda name: self._builder.end(_tag(name))
        parser.CharacterDataHandler = self._builder.data
        parser.ExternalEntityRefHandler = self._external_entity
        parser.SkippedEntityHandler = self._undefined_entity
        self._parsers = [parser]
        self._parse(self.path.read_bytes())
        return self._builder.close()

    def _start(self, name: str, attributes: dict[str, str]) -> None:
        self._builder.start(
            _tag(name), {_tag(key): value for key, value in attributes.items()}
        )

    def _parse(self, data: bytes) -> None:
        parser = self._parsers[-1]
        try:
            parser.Parse(data, True)
        except expat.ExpatError as exc:
            raise self._error(str(exc), exc.code, exc.lineno, exc.offset) from exc

    def _error(self, text: str, code: int, line: int, column: int) -> ET.ParseError:
        if len(self._open) > 1:
            text = f"{self._open[-1].name}: {text}"
        error = ET.ParseError(text)
        error.code = code
        error.position = line, column
        return error

    def _undefined_entity(self, name: str, is_parameter_entity: bool) -> None:
        if is_parameter_entity:
            return
        parser = self._parsers[-1]
        line, column = parser.CurrentLineNumber, parser.CurrentColumnNumber
        raise self._error(
            f"undefined entity &{name};: line {line}, column {column}",
            expat.errors.codes[expat.errors.XML_ERROR_UNDEFINED_ENTITY],
            line,
            column,
        )

    def _external_entity(
        self, context: str, base: str | None, system: str | None, public: str | None
    ) -> int:
        name = system or ""
        parser = self._parsers[-1]
        try:
            path = self._entity_path(name)
            data = path.read_bytes()
        except (OSError, ValueError) as exc:
            # Go on without its contents.
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            self.problems[file_name(name)] = reason
            return 1
        if path in self._open or len(self._open) >= MAX_ENTITY_DEPTH:
            line, column = parser.CurrentLineNumber, parser.CurrentColumnNumber
            raise self._error(
                f"recursive entity reference: line {line}, column {column}",
                expat.errors.codes[expat.errors.XML_ERROR_RECURSIVE_ENTITY_REF],
                line,
                column,
            )
        self.files.setdefault(path, hashlib.sha256(data).hexdigest())
        self._parsers.append(parser.ExternalEntityParserCreate(context))
        self._open.append(path)
        self._parse(data)
        self._open.pop()
        self._parsers.pop()
        return 1

    def _entity_path(self, name: str) -> Path:
        """The entity's file. Every entity is declared in the main file, because
        external DTDs are not read, so its name is relative to that file."""
        directory = self.path.resolve().parent
        named = directory / name
        if not named.is_file():
            named = directory / unquote(name)  # it is a URI reference
        path = named.resolve()
        if name and not os.path.isdir(path):
            self.referenced.add(path)
        if (
            not name
            or "://" in name
            or Path(name).is_absolute()
            or not path.is_relative_to(self.input_directory)
        ):
            raise ValueError("expected a relative file within the input directory")
        # A link must have an allowed name and lead to an allowed file.
        for file in (Path(os.path.normpath(named)), path):
            self._check_name(file)
        if not path.is_file():
            raise ValueError("missing file")
        return path

    def _check_name(self, file: Path) -> None:
        # Folders above the input directory may be hidden.
        if file.is_relative_to(self.input_directory):
            parts = file.relative_to(self.input_directory).parts
        else:
            parts = (file.name,)
        if any(part.startswith(".") for part in parts):
            raise ValueError(
                "hidden files and folders (names starting with a dot) are not read; "
                "move or rename the file"
            )
        if file.suffix.lower() not in ENTITY_SUFFIXES:
            raise ValueError(
                "only .xml or .gdml files can be included; rename the file"
            )


def file_name(name: str) -> str:
    """The last part of a file reference for messages, which must not show the
    folders of an absolute path, whether it is written for Windows or not."""
    return PureWindowsPath(unquote(name)).name


def _tag(name: str) -> str:
    return "{" + name if "}" in name else name
