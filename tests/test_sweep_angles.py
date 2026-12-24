"""Angles beyond a full turn, zero and negative ones.

The expected shapes, and which solids Geant4 rejects, were checked with Geant4
11.4 (volume, extent and its reader).
"""

import math

import pytest

from gdml_inspector import geometry

from .helpers import assert_closed_edges, bounds, scene_builder, vertices

PLANES = '<zplane rmin="2" rmax="10" z="-10"/><zplane rmin="2" rmax="10" z="10"/>'
SOLIDS = {
    "tube": '<tube name="s" rmin="2" rmax="10" z="20" {}/>',
    "cutTube": '<cutTube name="s" rmin="2" rmax="10" z="20" lowX="0" lowY="0" '
    'lowZ="-1" highX="0" highY="0" highZ="1" {}/>',
    "cone": '<cone name="s" rmin1="2" rmax1="10" rmin2="2" rmax2="10" z="20" {}/>',
    "torus": '<torus name="s" rmin="1" rmax="3" rtor="7" {}/>',
    "sphere": '<sphere name="s" rmin="2" rmax="10" {}/>',
    "polycone": f'<polycone name="s" {{}}>{PLANES}</polycone>',
    "polyhedra": f'<polyhedra name="s" numsides="5" {{}}>{PLANES}</polyhedra>',
}
REJECTED_IF_NEGATIVE = ["tube", "cutTube", "cone", "torus", "sphere"]


@pytest.fixture
def build(write_gdml):
    def build(solid):
        path = write_gdml(
            solids=solid,
            structure='<volume name="W"><materialref ref="G4_Si"/>'
            '<solidref ref="s"/></volume>',
            world="W",
        )
        builder = scene_builder(path)
        builder.parse()
        triangles, _ = builder.solid_mesh("s")
        problems = [
            (d.code, d.severity, d.message) for d in builder.scene.diagnostics.values()
        ]
        return triangles, problems

    return build


def phi(start, delta, unit="deg"):
    return f'startphi="{start}" deltaphi="{delta}" aunit="{unit}"'


def assert_closed(triangles):
    assert triangles
    assert_closed_edges(triangles)


def volume(triangles):
    return geometry.signed_volume(triangles)


@pytest.mark.parametrize("kind", SOLIDS)
def test_more_than_a_full_turn_is_a_full_turn(build, kind):
    triangles, problems = build(SOLIDS[kind].format(phi(30, 400)))
    full, nothing = build(SOLIDS[kind].format(phi(30, 360)))
    assert nothing == []
    assert_closed(triangles)
    assert triangles == full
    ((code, severity, message),) = problems
    assert (code, severity) == ("invalid-solid", "warning")
    assert "deltaphi is 400 degrees; drawn as a full turn" in message


@pytest.mark.parametrize("delta", [0, -90, -400])
@pytest.mark.parametrize("kind", ["polycone", "polyhedra"])
def test_polycones_without_a_positive_sweep_are_full(build, kind, delta):
    triangles, problems = build(SOLIDS[kind].format(phi(30, delta)))
    assert triangles == build(SOLIDS[kind].format(phi(30, 360)))[0]
    assert [p[:2] for p in problems] == [("invalid-solid", "warning")]


@pytest.mark.parametrize("kind", REJECTED_IF_NEGATIVE)
def test_a_negative_sweep_is_drawn_with_a_warning(build, kind):
    triangles, problems = build(SOLIDS[kind].format(phi(30, -90)))
    assert_closed(triangles)
    same, _ = build(SOLIDS[kind].format(phi(-60, 90)))
    assert volume(triangles) == pytest.approx(volume(same))
    # Also in the same place: from -60 to 30 degrees.
    assert bounds(vertices(triangles)) == pytest.approx(bounds(vertices(same)))
    ((code, severity, message),) = problems
    assert (code, severity) == ("invalid-solid", "warning")
    assert "Geant4 cannot load this solid" in message


@pytest.mark.parametrize("kind", REJECTED_IF_NEGATIVE)
def test_a_zero_sweep_is_an_error(build, kind):
    triangles, problems = build(SOLIDS[kind].format(phi(30, 0)))
    assert triangles == []
    assert [p[:2] for p in problems] == [("invalid-solid", "error")]


@pytest.mark.parametrize("delta", ["6.28318", "6.283185307", "6.2832", "6.284"])
@pytest.mark.parametrize("kind", SOLIDS)
def test_a_rounded_full_turn_is_closed_without_a_warning(build, kind, delta):
    triangles, problems = build(SOLIDS[kind].format(phi(0, delta, "rad")))
    assert problems == []
    assert_closed(triangles)
    full, _ = build(SOLIDS[kind].format(phi(0, 360)))
    assert len(triangles) == len(full)


@pytest.mark.parametrize("kind", SOLIDS)
def test_almost_a_full_turn_has_end_faces(build, kind):
    triangles, problems = build(SOLIDS[kind].format(phi(0, 359.8)))
    assert problems == []
    assert_closed(triangles)


@pytest.mark.parametrize(
    "start, delta, drawn, text",
    [
        (0, 200, (0, 180), "drawn up to 180, as in Geant4"),
        (30, 180, (30, 150), "drawn up to 180, as in Geant4"),
        (-10, 50, (0, 40), "Geant4 cannot load this solid"),
        (90, -30, (60, 30), "Geant4 cannot load this solid"),
        (30, 150, (30, 150), None),
    ],
)
def test_theta_outside_its_range(build, start, delta, drawn, text):
    def sphere(start, delta):
        return build(
            f'<sphere name="s" rmax="10" deltaphi="360" starttheta="{start}" '
            f'deltatheta="{delta}" aunit="deg"/>'
        )

    triangles, problems = sphere(start, delta)
    assert_closed(triangles)
    assert volume(triangles) == pytest.approx(volume(sphere(*drawn)[0]))
    assert [text in p[2] for p in problems] == ([True] if text else [])


def test_the_exact_volume_of_a_clamped_tube(build):
    triangles, _ = build(SOLIDS["tube"].format(phi(0, 400)))
    exact = math.pi * (10**2 - 2**2) * 20
    assert volume(triangles) == pytest.approx(exact, rel=0.05)
