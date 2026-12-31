"""The units of solids in a comparison (#194): each value has the size that
Geant4 gives it, whatever units the two files are written in."""

import math

import pytest

from gdml_inspector import diff
from gdml_inspector.semantic import build_model

CORNERS = {"a": (0, 0, 0), "b": (1, 0, 0), "c": (0, 1, 0), "d": (0, 0, 1)}

SOLID_ASPECTS = {"solidType", "dimensions", "solidStructure"}


def _tet(lunit=""):
    vertices = 'vertex1="a" vertex2="b" vertex3="c" vertex4="d"'
    return f'<tet name="shape" {vertices} {lunit}/>'


def _tessellated(*attributes, solid=""):
    """Two triangles and a quadrangle, each with its own attributes."""
    facets = (
        'triangular vertex1="a" vertex2="c" vertex3="b"',
        'triangular vertex1="a" vertex2="b" vertex3="d"',
        'quadrangular vertex1="a" vertex2="b" vertex3="c" vertex4="d"',
    )
    attributes = attributes or ("",) * 3
    body = "".join(f"<{f} {a}/>" for f, a in zip(facets, attributes, strict=True))
    return f'<tessellated name="shape" {solid}>{body}</tessellated>'


@pytest.fixture
def report(write_gdml):
    def file(solid, corners, unit):
        positions = "".join(
            f'<position name="{name}" x="{x}" y="{y}" z="{z}" unit="{unit}"/>'
            for name, (x, y, z) in corners.items()
        )
        return build_model(
            write_gdml(
                define=positions,
                solids=solid,
                structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/><positionref ref="b"/></physvol>
</volume>""",
            )
        )

    def compare(a, b, *, corners=(CORNERS, CORNERS), units=("mm", "mm"), **options):
        models = [file(*args) for args in zip((a, b), corners, units, strict=True)]
        result = diff.build_report(*models, **options)
        assert result["complete"]
        return result

    return compare


def _solid_changes(result):
    (changed,) = result["changed"]
    assert "solidStructure" not in changed
    return {
        key: (round(change["from"], 9), round(change["to"], 9), change["unit"])
        for key, change in changed["dimensions"].items()
    }


def _scaled(factor, corners=CORNERS):
    return {name: tuple(v * factor for v in p) for name, p in corners.items()}


# --- tet and tessellated ----------------------------------------------------


def test_lunit_of_a_tet_is_compared(report):
    result = report(_tet('lunit="mm"'), _tet('lunit="cm"'))
    assert _solid_changes(result) == {
        "vertex2.x": (1, 10, "mm"),
        "vertex3.y": (1, 10, "mm"),
        "vertex4.z": (1, 10, "mm"),
    }


def test_lunit_of_one_facet_is_compared(report):
    mm = 'lunit="mm"'
    result = report(_tessellated(mm, mm, mm), _tessellated(mm, mm, 'lunit="cm"'))
    assert _solid_changes(result) == {
        "quadrangular[0].vertex2.x": (1, 10, "mm"),
        "quadrangular[0].vertex3.y": (1, 10, "mm"),
        "quadrangular[0].vertex4.z": (1, 10, "mm"),
    }


@pytest.mark.parametrize("shape", [_tet, lambda unit: _tessellated(unit, unit, unit)])
def test_equal_vertices_in_other_units_are_no_difference(report, shape):
    """The position's own unit and lunit are both factors. The placement uses
    one of the positions too, where lunit does not apply."""
    result = report(
        shape('lunit="mm"'),
        shape('lunit="cm"'),
        corners=(CORNERS, _scaled(0.1)),
    )
    (changed,) = result["changed"]
    assert not SOLID_ASPECTS & set(changed)
    assert changed["translation"]["to"] == pytest.approx([0.1, 0, 0])

    # 1 mm * 1000 = 0.1 m * 10
    result = report(
        shape('lunit="m"'),
        shape('lunit="cm"'),
        corners=(CORNERS, _scaled(0.1)),
        units=("mm", "m"),
    )
    (changed,) = result["changed"]
    assert not SOLID_ASPECTS & set(changed)


@pytest.mark.parametrize("shape", [_tet, lambda unit: _tessellated(unit, unit, unit)])
def test_a_missing_lunit_is_mm(report, shape):
    assert report(shape(""), shape('lunit="mm"'))["changed"] == []


def test_units_of_the_tessellated_solid_do_not_reach_its_facets(report):
    """Geant4 reads lunit from each facet only."""
    result = report(_tessellated(), _tessellated(solid='lunit="cm"'))
    assert result["changed"] == []


def test_the_tolerance_applies_to_the_resulting_vertex(report):
    moved = CORNERS | {"b": (1 + 5e-7, 0, 0)}
    corners = (CORNERS, moved)
    assert report(_tet(), _tet(), corners=corners)["changed"] == []
    metres = _tet('lunit="m"')
    result = report(metres, metres, corners=corners)
    assert set(_solid_changes(result)) == {"vertex2.x"}
    assert report(metres, metres, corners=corners, tolerance=1e-3)["changed"] == []


# --- RELATIVE facets --------------------------------------------------------


SHIFTED = {"a": (5, 6, 7), "b": (6, 6, 7), "c": (5, 7, 7), "d": (5, 6, 8)}
OFFSETS = CORNERS | {"a": (5, 6, 7)}
RELATIVE = 'type="RELATIVE" lunit="cm"'
ABSOLUTE = 'type="ABSOLUTE" lunit="cm"'


def test_relative_and_absolute_facets_with_equal_vertices_are_equal(report):
    result = report(
        _tessellated(*[RELATIVE] * 3),
        _tessellated(*['lunit="cm"'] * 3),
        corners=(OFFSETS, SHIFTED),
    )
    (changed,) = result["changed"]  # the placement uses position b
    assert not SOLID_ASPECTS & set(changed)


def test_facet_type_changes_the_vertices(report):
    result = report(
        _tessellated(RELATIVE, ABSOLUTE, ABSOLUTE),
        _tessellated(ABSOLUTE, ABSOLUTE, ABSOLUTE),
        corners=(OFFSETS, OFFSETS),
    )
    assert _solid_changes(result) == {
        f"triangular[0].vertex{i}.{axis}": (value, value - origin, "mm")
        for i, corner in ((2, "c"), (3, "b"))
        for axis, value, origin in zip(
            "xyz",
            (10 * v for v in SHIFTED[corner]),
            (10 * v for v in SHIFTED["a"]),
            strict=True,
        )
    }


def test_the_default_facet_type_is_absolute(report):
    result = report(_tessellated(), _tessellated(*['type="ABSOLUTE"'] * 3))
    assert result["changed"] == []


def test_attribute_order_does_not_matter_for_relative_facets(report):
    facet = '<tessellated name="shape"><triangular {}/></tessellated>'
    first = 'type="RELATIVE" vertex1="a" vertex2="b" vertex3="c"'
    last = 'vertex3="c" vertex2="b" vertex1="a" type="RELATIVE"'
    result = report(facet.format(first), facet.format(last), corners=(OFFSETS, OFFSETS))
    assert result["changed"] == []


# --- every other solid ------------------------------------------------------

# Per solid: lengths, angles, and values that have no unit, as in
# G4GDMLReadSolids.cc of Geant4 11.4.
SOLIDS = {
    "box": ("x y z", "", ""),
    "cone": ("rmin1 rmax1 rmin2 rmax2 z", "startphi deltaphi", ""),
    "elcone": ("zmax zcut", "", "dx dy"),
    "ellipsoid": ("ax by cz zcut1 zcut2", "", ""),
    "eltube": ("dx dy dz", "", ""),
    "hype": ("rmin rmax z", "inst outst", ""),
    "orb": ("r", "", ""),
    "para": ("x y z", "alpha theta phi", ""),
    "paraboloid": ("rlo rhi dz", "", ""),
    "sphere": ("rmin rmax", "startphi deltaphi starttheta deltatheta", ""),
    "torus": ("rmin rmax rtor", "startphi deltaphi", ""),
    "arb8": (
        "dz " + " ".join(f"v{i}{axis}" for i in range(1, 9) for axis in "xy"),
        "",
        "",
    ),
    "trap": ("z y1 x1 x2 y2 x3 x4", "theta phi alpha1 alpha2", ""),
    "trd": ("x1 x2 y1 y2 z", "", ""),
    "tube": ("rmin rmax z", "startphi deltaphi", ""),
    "cutTube": (
        "rmin rmax z",
        "startphi deltaphi",
        "lowX lowY lowZ highX highY highZ",
    ),
    "twistedbox": ("x y z", "PhiTwist", ""),
    "twistedtrap": ("z y1 x1 x2 y2 x3 x4", "PhiTwist Theta Phi Alph", ""),
    "twistedtrd": ("x1 x2 y1 y2 z", "PhiTwist", ""),
    "twistedtubs": (
        "endinnerrad endouterrad zlen midinnerrad midouterrad negativeEndz "
        "positiveEndz",
        "twistedangle totphi phi",
        "nseg",
    ),
    "reflectedSolid": ("dx dy dz", "rx ry rz", "sx sy sz"),
    "polycone": ("zplane.rmin zplane.rmax zplane.z", "startphi deltaphi", ""),
    "polyhedra": ("zplane.rmin zplane.rmax zplane.z", "startphi deltaphi", "numsides"),
    "genericPolycone": ("rzpoint.r rzpoint.z", "startphi deltaphi", ""),
    "genericPolyhedra": ("rzpoint.r rzpoint.z", "startphi deltaphi", "numsides"),
    "xtru": (
        "twoDimVertex.x twoDimVertex.y section.zPosition section.xOffset "
        "section.yOffset",
        "",
        "section.scalingFactor",
    ),
}


def _solid(tag, lunit, aunit, length=1.0, angle=1.0, child_attributes=""):
    """The solid with the value 1 mm, 1 rad or 1 everywhere, times a factor."""
    own, nested = [f'lunit="{lunit}" aunit="{aunit}"'], {}
    if tag == "reflectedSolid":
        own.append('solid="world_box"')
    for names, value in zip(SOLIDS[tag], (length, angle, 1.0), strict=True):
        for name in names.split():
            child, _, key = name.rpartition(".")
            (nested.setdefault(child, []) if child else own).append(
                f'{key}="{value!r}"'
            )
    children = "".join(
        f"<{child} {' '.join(attributes)} {child_attributes}/>"
        for child, attributes in nested.items()
    )
    return f'<{tag} name="shape" {" ".join(own)}>{children}</{tag}>'


@pytest.mark.parametrize("tag", SOLIDS)
def test_units_apply_to_the_values_geant4_applies_them_to(report, tag):
    millimetres = _solid(tag, "mm", "rad")
    equal = _solid(tag, "cm", "deg", length=0.1, angle=math.degrees(1))
    assert report(millimetres, equal)["changed"] == []

    lengths, angles, _ = (
        {name.replace(".", "[0].") for name in names.split()} for names in SOLIDS[tag]
    )
    changes = _solid_changes(report(millimetres, _solid(tag, "cm", "rad")))
    assert changes == {name: (1, 10, "mm") for name in lengths}
    if angles:
        changes = _solid_changes(report(millimetres, _solid(tag, "mm", "mrad")))
        assert changes == {name: (1, 1e-3, "rad") for name in angles}


@pytest.mark.parametrize("unit", ['lunit="cm"', 'unit="cm"', 'lunit="nonsense"'])
@pytest.mark.parametrize(
    "tag", ["polycone", "polyhedra", "xtru", "genericPolycone", "genericPolyhedra"]
)
def test_a_unit_on_a_nested_element_has_no_effect(report, tag, unit):
    nested = _solid(tag, "mm", "rad", child_attributes=unit)
    assert report(_solid(tag, "mm", "rad"), nested)["changed"] == []


def test_the_unit_of_a_scaled_solids_scale(report):
    """Geant4 11.4.0 applies the unit of an inline scale, but not of a named one."""

    def scaled(unit, z=2):
        return (
            '<scaledSolid name="shape"><solidref ref="world_box"/>'
            f'<scale x="1" y="1" z="{z}" {unit}/></scaledSolid>'
        )

    assert report(scaled(""), scaled('unit="mm"'))["changed"] == []
    changes = _solid_changes(report(scaled(""), scaled('unit="cm"')))
    assert changes == {"scale.x": (1, 10, ""), "scale.y": (1, 10, "")} | {
        "scale.z": (2, 20, "")
    }


def _cut_tube(x, z):
    return (
        '<cutTube name="shape" rmax="1" z="10" deltaphi="1" '
        f'lowX="{x}" lowY="0" lowZ="{-z}" highX="0" highY="0" highZ="1"/>'
    )


def test_rounding_of_a_cut_tube_normal_is_no_difference(report):
    straight, tilted = _cut_tube(0, 1), _cut_tube(1e-3, 1)
    assert report(straight, _cut_tube(6.1e-17, 1))["changed"] == []
    changes = _solid_changes(report(straight, tilted))
    assert changes == {"lowX": (0, pytest.approx(1e-3), "")}
    assert report(straight, tilted, angle_tolerance=1e-2)["changed"] == []


def test_the_length_of_a_cut_tube_normal_does_not_matter(report):
    assert report(_cut_tube(0.1, 1), _cut_tube(0.2, 2))["changed"] == []
    assert report(_cut_tube(0.1, 1), _cut_tube(0.2, 1))["changed"] != []
    # Not a direction; Geant4 takes the default.
    assert report(_cut_tube(0, 0), _cut_tube(0, 0))["changed"] == []
