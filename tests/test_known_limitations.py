"""Regression checks for previously documented geometry limitations."""

from .helpers import scene_builder


def test_unknown_length_unit_has_an_actionable_diagnostic(single_volume):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="furlong"/>')
    try:
        scene = scene_builder(path).build()
    except ValueError as error:
        assert "unit" in str(error).lower()
    else:
        assert any("unit" in warning.lower() for warning in scene["meta"]["warnings"])
