import pytest

from gdml_inspector import cli


@pytest.mark.parametrize("mode", ["first", "second", "validate"])
def test_unknown_xml_encoding(mode, tmp_path, example_gdml, capsys):
    bad = tmp_path / "unknown.gdml"
    bad.write_bytes(b'<?xml version="1.0" encoding="UNKNOWN"?><gdml/>')
    args = {
        "first": ["--diff", str(bad), str(example_gdml)],
        "second": ["--diff", str(example_gdml), str(bad)],
        "validate": ["--validate-only", str(bad)],
    }
    try:
        status = cli.main(args[mode])
    except LookupError as exc:
        raise AssertionError("The CLI must report an XML input error") from exc

    assert status == (1 if mode == "validate" else 2)
    err = capsys.readouterr().err
    assert bad.name in err
    assert "UNKNOWN" in err
    assert "Traceback" not in err
