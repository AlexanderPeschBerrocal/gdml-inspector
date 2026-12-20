"""Both viewers present the same export summary before user interaction."""

import pytest

from gdml_inspector import cli

from .test_placements import fixture, replica


@pytest.mark.parametrize("lazy", [False, True])
def test_expanded_and_truncated_summary(page, tmp_path, write_gdml, lazy):
    path = fixture(write_gdml, replica("x", 250))
    output = tmp_path / "replicas.html"
    args = ["--lazy"] if lazy else []
    assert (
        cli.main(
            [
                *args,
                str(path),
                "--backend",
                "python",
                "--max-objects",
                "2",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    page.goto(output.as_uri())
    assert (
        page.locator("#completeness .completeness-head").text_content()
        == "Drew 2 of 5 placements"
    )
    assert (
        page.locator('#completeness [data-status="truncated"] b').text_content() == "2"
    )
    assert (
        page.locator('#completeness [data-status="excluded"] b').text_content() == "1"
    )
