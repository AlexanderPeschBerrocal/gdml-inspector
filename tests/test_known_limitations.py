"""Regression checks for previously documented geometry limitations."""

import pytest

from .helpers import scene_builder


def test_an_unknown_length_unit_is_drawn_in_mm_with_an_error(single_volume):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="furlong"/>')
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    (entry,) = meta["diagnostics"]
    assert (entry["severity"], entry["category"]) == ("error", "numeric")
    assert "furlong" in entry["message"] and "mm" in entry["message"]
