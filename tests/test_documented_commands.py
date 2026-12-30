"""The commands and code in README.md and the user guide run as they are written,
in a checkout, with the files in examples/."""

import json
import re
import shlex
import shutil
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gdml_inspector import cli

ROOT = Path(__file__).resolve().parents[1]


def blocks(page: str, language: str) -> list[str]:
    text = (ROOT / page).read_text("utf-8")
    return re.findall(rf"^```{language}\n(.*?)^```", text, re.MULTILINE | re.DOTALL)


def commands(page: str, program: str) -> list[str]:
    lines = "\n".join(blocks(page, "bash")).replace("\\\n", " ").splitlines()
    return [" ".join(line.split()) for line in lines if line.startswith(program + " ")]


README = commands("README.md", "gdml-inspector")
GUIDE = commands("docs/user-guide.md", "gdml-inspector")


@pytest.fixture
def checkout(tmp_path, monkeypatch) -> Path:
    """A folder with the example files, as the current directory."""
    shutil.copytree(ROOT / "examples", tmp_path / "examples")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_all_kinds_of_commands_are_found():
    for page in (README, GUIDE):
        for option in ("--lazy", "--diff", "--compare", "--gltf"):
            assert any(option in command for command in page), option


@pytest.mark.parametrize("command", dict.fromkeys(README + GUIDE))
def test_documented_command(command, checkout, monkeypatch, capsys):
    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", lambda server: None)
    args = shlex.split(command, comments=True)[1:]
    serve = "--serve" in args
    # The default port may be in use on this machine.
    code = cli.main([*args, *(["--port", "0"] if serve else [])])

    captured = capsys.readouterr()
    assert code == (1 if "--diff" in args else 0), captured.err
    assert "warning" not in captured.err.lower()
    assert len(opened) == serve
    outputs = [
        args[i + 1]
        for i, arg in enumerate(args)
        if arg in ("--out", "--report", "--bundle")
    ]
    assert outputs or serve
    for output in outputs:
        assert (checkout / output).stat().st_size > 0


def test_readme_python_example(checkout, capsys):
    (code,) = blocks("README.md", "python")
    exec(compile(code, "README.md", "exec"), {})
    assert capsys.readouterr().out.startswith("5 Bounds(")


def test_readme_install_commands():
    text = (ROOT / "README.md").read_text("utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text("utf-8")
    extras = pyproject.partition("[project.optional-dependencies]\n")[2]
    named = re.findall(r"pip install '\.\[(\w+)\]'", text)
    assert named
    for extra in named:
        assert re.search(rf"^{extra} = ", extras, re.MULTILINE), extra
    # A link to one release would be wrong after the next one.
    assert "/releases/latest)" in text
    assert not re.search(r"releases/(tag|download)/|\.whl\b.*\d{4}\.\d", text)


def test_the_modified_example_shows_different_kinds_of_changes(checkout):
    example, modified = "examples/detector.gdml", "examples/detector-modified.gdml"
    assert cli.main(["--diff", example, modified, "--report", "diff.json"]) == 1

    report = json.loads((checkout / "diff.json").read_text("utf-8"))
    assert report["complete"] is True
    summary = report["summary"]
    assert (summary["added"], summary["changed"], summary["unchanged"]) == (1, 4, 2)
