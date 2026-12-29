from gdml_inspector import diff
from gdml_inspector.semantic import build_model


def test_diff_scales_tet_and_facet_vertices_by_lunit(single_volume):
    positions = """
    <position name="a" x="0"/>
    <position name="b" x="1" unit="cm"/>
    <position name="c" y="1"/>
    <position name="d" z="1"/>
    """
    vertices = 'vertex1="a" vertex2="b" vertex3="c"'
    tet = f'<tet name="shape" {vertices} vertex4="d" lunit="{{unit}}"/>'
    mesh = (
        f'<tessellated name="shape"><triangular {vertices} lunit="{{unit}}"/>'
        "</tessellated>"
    )

    def changes(solid, key):
        before = single_volume(solid.format(unit="mm"), define=positions)
        after = single_volume(solid.format(unit="cm"), define=positions)
        report = diff.build_report(build_model(before), build_model(after), 1e-6)
        return [entry["dimensions"][key] for entry in report["changed"]]

    expected = {"from": 10.0, "to": 100.0, "unit": "mm"}
    assert (changes(tet, "vertex2.x"), changes(mesh, "triangular[0].vertex2.x")) == (
        [expected],
        [expected],
    )
