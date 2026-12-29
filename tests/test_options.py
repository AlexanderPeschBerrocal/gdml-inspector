"""Option values are checked, and options without effect give a warning."""

import argparse
import re

import pytest

from gdml_inspector import cli, compare, diff, gltf, lazy, server, standalone


@pytest.fixture
def run(example_gdml, tmp_path, capsys, monkeypatch):
    """Runs a mode on the example; returns (exit code, stdout, stderr)."""
    for module in (standalone, compare, lazy):
        monkeypatch.setattr(module, "serve_file", lambda *args, **kwargs: None)
    monkeypatch.setattr(server.tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    def call(mode, *options):
        files = [str(example_gdml)] * (2 if mode in ("--diff", "--compare") else 1)
        try:
            code = cli.main([*([mode] if mode else []), *files, *options])
        except SystemExit as exit_:
            code = exit_.code
        printed = capsys.readouterr()
        return code, printed.out, printed.err

    return call


EXPORTS = ["", "--lazy", "--gltf", "--compare"]


@pytest.mark.parametrize(
    ("mode", "option", "value", "message"),
    [
        *((m, "--max-objects", "-1", "must be at least 0, not -1") for m in EXPORTS),
        *((m, "--max-vertices", "-1", "must be at least 0, not -1") for m in EXPORTS),
        ("", "--max-objects", "many", "'many' is not a whole number"),
        ("--lazy", "--chunk-vertices", "2", "must be at least 3, not 2"),
        ("--lazy", "--memory-budget", "-1", "must be at least 0, not -1"),
        *(
            (m, "--port", port, f"must be between 0 and 65535, not {port}")
            for m in ("", "--lazy", "--compare")
            for port in ("-1", "70000")
        ),
        *(
            (m, option, value, f"must be a finite number of at least 0, not {value}")
            for m in ("--diff", "--compare")
            for option in ("--tolerance", "--angle-tolerance", "--relative-tolerance")
            for value in ("-1", "nan", "inf")
        ),
        ("--gltf", "--out", "model.obj", "'model.obj' does not end in .glb or .gltf"),
        ("--gltf", "--out", "model", "'model' does not end in .glb or .gltf"),
    ],
)
def test_a_wrong_value_is_refused(run, tmp_path, mode, option, value, message):
    code, out, err = run(mode, option, value)
    assert code == 2
    assert f"argument {option}: {message}" in err
    assert "Wrote" not in out
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("mode", "options"),
    [
        ("", ["--max-objects", "0", "--max-vertices", "0"]),
        ("", ["--serve", "--port", "0"]),
        ("", ["--serve", "--port", "65535", "--no-browser"]),
        ("", ["--strict", "--fail-on", "budget"]),
        ("--lazy", ["--chunk-vertices", "3", "--memory-budget", "0"]),
        ("--lazy", ["--grouping", "hierarchy", "--group-depth", "1"]),
        ("--lazy", ["--grouping", "spatial", "--grid-cell", "100"]),
        ("--lazy", ["--default-load", "ALL"]),
        ("--diff", ["--tolerance", "0", "--backend", "python"]),
    ],
)
def test_values_at_the_limits_and_complete_options_are_accepted(run, mode, options):
    code, _, err = run(mode, *options)
    assert code == 0
    assert "warning" not in err


@pytest.mark.parametrize(
    ("mode", "options", "message"),
    [
        *(
            (m, options, f"{options[0]} has no effect without --serve")
            for m in ("", "--lazy", "--compare")
            # The default value is a given option too.
            for options in (["--port", "8765"], ["--no-browser"])
        ),
        *(
            (m, options, f"{options[0]} has no effect without {partner}")
            for m in ("", "--lazy")
            for options, partner in (
                (["--fail-on", "budget"], "--strict"),
                (["--report-format", "full"], "--report"),
            )
        ),
        (
            "",
            ["--debug-solid", "x"],
            "--debug-solid has no effect without --debug-pyg4ometry-mesh",
        ),
        (
            "--lazy",
            ["--group-depth", "3"],
            "--group-depth has no effect without --grouping hierarchy",
        ),
        (
            "--lazy",
            ["--grid-cell", "9", "--grouping", "material"],
            "--grid-cell has no effect without --grouping spatial",
        ),
        (
            "",
            ["--validate-only", "--serve"],
            "--serve has no effect with --validate-only",
        ),
        (
            "--lazy",
            ["--validate-only", "--bundle", "x.zip"],
            "--bundle has no effect with --validate-only",
        ),
    ],
)
def test_an_option_without_effect_gives_one_warning(run, mode, options, message):
    code, _, err = run(mode, *options)
    assert code == 0
    assert err == f"gdml-inspector: warning: {message}\n"


def test_an_unknown_subsystem_gives_a_warning(run, tmp_path):
    export = ["--out", str(tmp_path / "v.html"), "--grouping", "material"]
    code, out, err = run("--lazy", *export, "--default-load", "Nope")
    assert code == 0
    assert "--default-load Nope: there is no such subsystem; this export has" in err

    known = re.search(r"this export has ([^,\n]+)", err)[1]
    reuse = ["--out", str(tmp_path / "v.html"), "--reuse-assets"]
    for name, warned in (("Nope", True), (known.upper(), False)):
        code, _, err = run("--lazy", *reuse, "--default-load", name)
        assert code == 0
        assert ("no such subsystem" in err) is warned


def test_reusing_assets_names_the_checks_it_skips(run, tmp_path):
    out = ["--out", str(tmp_path / "v.html")]
    options = ["--grouping", "hierarchy", "--group-depth", "1"]
    assert run("--lazy", *out, *options)[0] == 0
    code, _, err = run("--lazy", *out, "--reuse-assets", "--strict")
    assert code == 0
    assert "--strict has no effect with --reuse-assets" in err
    # Compared with the existing export, so it does have an effect.
    assert run("--lazy", *out, "--reuse-assets", "--group-depth", "1")[2] == ""


@pytest.mark.parametrize(
    ("modes", "message"),
    [
        (["--diff", "--gltf"], "--gltf and --diff cannot be combined"),
        (["--lazy", "--diff"], "--diff and --lazy cannot be combined"),
        (["--compare", "--lazy"], "--compare and --lazy cannot be combined"),
    ],
)
def test_modes_cannot_be_combined(run, modes, message):
    code, _, err = run(*modes)
    assert code == 2
    assert err == f"gdml-inspector: {message}\n"


@pytest.mark.parametrize("content", ["<gdml", "<html/>"], ids=["malformed", "not GDML"])
def test_diff_does_not_report_a_bad_file_as_a_difference(
    example_gdml, tmp_path, capsys, content
):
    bad = tmp_path / "bad.gdml"
    bad.write_text(content, encoding="utf-8")
    assert cli.main(["--diff", str(example_gdml), str(bad)]) == 2
    assert capsys.readouterr().err.startswith("gdml-inspector: ")


def test_a_served_lazy_export_does_not_ask_for_serve(run):
    assert "use --serve" in run("--lazy")[1]
    assert "use --serve" not in run("--lazy", "--serve")[1]


@pytest.mark.parametrize("module", [standalone, lazy, gltf, compare, diff])
def test_every_option_is_explained_with_its_default(module, monkeypatch, capsys):
    parsers = []
    parse = argparse.ArgumentParser.parse_args
    monkeypatch.setattr(
        argparse.ArgumentParser,
        "parse_args",
        lambda self, argv: parsers.append(self) or parse(self, argv),
    )
    with pytest.raises(SystemExit):
        module.parse_args(["--help"])
    text = " ".join(capsys.readouterr().out.split())

    for action in parsers[0]._actions:
        assert action.help, action.dest
        if isinstance(action.default, int | float) and action.default is not False:
            assert f"(default: {action.default})" in text, action.dest
    if module is not diff:
        assert "(default: a new private folder in the temporary directory)" in text
    assert "(default: None)" not in text
    assert "(default: False)" not in text
    assert "(default: )" not in text
