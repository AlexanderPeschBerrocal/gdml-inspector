"""Loading of the packaged browser assets (works from an installed wheel)."""

from __future__ import annotations

import json
import re
import sys
from importlib.resources import files
from pathlib import Path

# Chromium's longest string (2**29 - 24). A longer script is dropped without
# an error, so the viewer stays empty. Firefox fails soon after.
MAX_SCRIPT_CHARACTERS = 536_870_888


def read_asset(name: str) -> str:
    return files("gdml_inspector.assets").joinpath(name).read_text(encoding="utf-8")


def embed_json(value: object) -> str:
    """JSON safe to place inside a <script> element. Escaping every ``<`` rules
    out ``</script>`` and also ``<!--`` with ``<script``, after which HTML
    ignores the element's real end. JSON uses ``<`` only inside strings."""
    return json.dumps(value, separators=(",", ":")).replace("<", "\\u003c")


def embed_script(value: object) -> str:
    """A JavaScript expression for a value, safe inside a <script> element.
    JSON is one, except that ``"__proto__": x`` in an object literal sets the
    prototype instead of a property; the computed key ``["__proto__"]`` does
    not. A quote inside a JSON string is escaped, so only real keys match."""
    text = embed_json(value)
    if '"__proto__":' not in text:
        return text
    return re.sub(r'(?<!\\)"__proto__":', '["__proto__"]:', text)


def render_template(name: str, tokens: dict[str, str]) -> str:
    """Fill ``__TOKEN__`` placeholders in a packaged HTML template in ONE pass,
    so text inserted for one token (GDML-derived JSON can contain anything,
    including the literal ``__SCENE__``) is never rescanned for the others."""
    pattern = re.compile("|".join(re.escape(f"__{token}__") for token in tokens))
    return pattern.sub(lambda match: tokens[match.group(0)[2:-2]], read_asset(name))


def largest_script(page: str) -> int:
    """Characters in the page's longest inline script element."""
    largest = 0
    position = page.find("<script")
    while position >= 0:
        start = page.index(">", position) + 1
        end = page.index("</script", start)
        largest = max(largest, end - start)
        position = page.find("<script", end)
    return largest


def write_page(page: str, output: Path, advice: str) -> None:
    """Write a viewer page, warning when browsers cannot open it."""
    output.write_text(page, encoding="utf-8")
    size = largest_script(page)
    if size >= MAX_SCRIPT_CHARACTERS:
        print(
            f"Warning: {output.name} is too large for a browser and will open "
            f"empty: it holds {size / 1e6:,.0f} MB in one script, and browsers "
            f"accept about {MAX_SCRIPT_CHARACTERS / 1e6:,.0f} MB. {advice}",
            file=sys.stderr,
        )
