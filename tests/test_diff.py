"""Semantic geometry diff: matching, independent change classification,
and the #9/#88 fixture strategy (reordering, address-suffix renames,
renamed-but-equivalent definitions, and one-property-at-a-time edits)."""

import math

import pytest

from gdml_inspector import diff, geometry
from gdml_inspector.semantic import build_model, compare_values


def _placed_leaf_gdml(
    write_gdml,
    *,
    solid='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
    material="G4_Si",
    placement="",
):
    return write_gdml(
        solids=solid,
        structure=f"""
<volume name="leaf"><materialref ref="{material}"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/>{placement}</physvol>
</volume>""",
    )


def _report(path_a, path_b, tolerance=1e-6, **tolerances):
    return diff.build_report(
        build_model(path_a), build_model(path_b), tolerance, **tolerances
    )


def _only_changed_aspects(entry):
    return {
        k for k in entry if k not in {"pathA", "pathB", "semanticPath", "incomplete"}
    }


# --- Unit tests for the shared geometry.py utilities -----------------------


def test_semantic_path_strips_every_segments_address_suffix():
    assert geometry.semantic_path("world0x1/group0x2/leaf0x3") == "world/group/leaf"


def test_solid_params_normalizes_units_and_only_present_attributes():
    import xml.etree.ElementTree as ET

    box = ET.fromstring('<box x="2" y="4" z="6" lunit="cm"/>')
    assert geometry.solid_params(box) == {"x": 20.0, "y": 40.0, "z": 60.0}

    tube = ET.fromstring(
        '<tube rmin="1" rmax="3" z="4" startphi="0" deltaphi="90" aunit="deg"/>'
    )
    params = geometry.solid_params(tube)
    assert params["deltaphi"] == pytest.approx(math.pi / 2)
    assert "lowX" not in params

    boolean = ET.fromstring('<union><first ref="a"/><second ref="b"/></union>')
    assert geometry.solid_params(boolean) == {}


def test_source_digest_is_a_sha256_of_the_exact_file_bytes(tmp_path):
    path = tmp_path / "f.txt"
    path.write_bytes(b"hello")
    import hashlib

    expected = "sha256:" + hashlib.sha256(b"hello").hexdigest()
    assert geometry.source_digest(path) == expected


# --- Unit tests for diff.decompose_matrix -----------------------------------


def test_decompose_matrix_identity():
    translation, scale, rotation = diff.decompose_matrix(
        [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]
    )
    assert translation == [0, 0, 0]
    assert scale == pytest.approx([1, 1, 1])
    assert rotation == pytest.approx([1, 0, 0, 0, 1, 0, 0, 0, 1])


def test_decompose_matrix_separates_translation_from_a_pure_rotation():
    m = geometry.matmul(geometry.translate(10, 20, 30), geometry.rot_z(math.pi / 2))
    flat = [v for row in m[:3] for v in row]
    translation, scale, rotation = diff.decompose_matrix(flat)
    assert translation == pytest.approx([10, 20, 30])
    assert scale == pytest.approx([1, 1, 1])
    # rot_z(90deg) column-major: col0=(0,1,0), col1=(-1,0,0), col2=(0,0,1)
    assert rotation == pytest.approx([0, 1, 0, -1, 0, 0, 0, 0, 1], abs=1e-12)


def test_decompose_matrix_separates_scale_from_rotation():
    m = geometry.scale_matrix(2, 3, 1)
    flat = [v for row in m[:3] for v in row]
    translation, scale, rotation = diff.decompose_matrix(flat)
    assert translation == [0, 0, 0]
    assert scale == pytest.approx([2, 3, 1])
    assert rotation == pytest.approx([1, 0, 0, 0, 1, 0, 0, 0, 1])


# --- Matching algorithm ------------------------------------------------------


def test_match_objects_pairs_by_raw_path_first():
    a = [{"path": "world/a"}, {"path": "world/b"}]
    b = [{"path": "world/b"}, {"path": "world/a"}]
    matched, added, removed, ambiguous = diff.match_objects(a, b)
    assert len(matched) == 2
    assert added == removed == ambiguous == []


def test_match_objects_pairs_a_sole_leftover_on_each_side():
    # Address-suffix-insensitive grouping puts both under "world/leaf", but
    # raw paths differ; with nothing else to choose between, they pair.
    a = [{"path": "world/leaf0x1"}]
    b = [{"path": "world/leaf0x2"}]
    matched, added, removed, ambiguous = diff.match_objects(a, b)
    assert matched == [(a[0], b[0])]
    assert added == removed == ambiguous == []


def test_unique_raw_paths_still_pair_when_no_position_matches():
    a = [{"path": "world/a0x1", "x": 1}, {"path": "world/a0x2", "x": 2}]
    b = [{"path": "world/a0x2", "x": 3}, {"path": "world/a0x1", "x": 4}]
    matched, added, removed, ambiguous = diff.match_objects(
        a, b, (lambda obj: obj["x"],)
    )
    assert [(left["x"], right["x"]) for left, right in matched] == [(1, 4), (2, 3)]
    assert added == removed == ambiguous == []


def test_match_objects_flags_repeated_raw_paths_as_ambiguous():
    # Two anonymous placements share the same raw path on each side; there
    # is no principled way to say which corresponds to which.
    a = [{"path": "world/leaf"}, {"path": "world/leaf"}]
    b = [{"path": "world/leaf"}, {"path": "world/leaf"}]
    matched, added, removed, ambiguous = diff.match_objects(a, b)
    assert matched == []
    assert ambiguous == [
        {
            "semanticPath": "world/leaf",
            "pathsA": ["world/leaf", "world/leaf"],
            "pathsB": ["world/leaf", "world/leaf"],
        }
    ]


def test_match_objects_reports_pure_additions_and_removals():
    a = [{"path": "world/gone"}]
    b = [{"path": "world/new"}]
    matched, added, removed, ambiguous = diff.match_objects(a, b)
    assert matched == ambiguous == []
    assert added == b
    assert removed == a


# --- End-to-end report classification ---------------------------------------


def test_translation_only_change_is_classified_as_translation(write_gdml):
    path_a = _placed_leaf_gdml(
        write_gdml, placement='<position x="0" y="0" z="0" unit="mm"/>'
    )
    path_b = _placed_leaf_gdml(
        write_gdml, placement='<position x="10" y="0" z="0" unit="mm"/>'
    )
    report = _report(path_a, path_b)
    assert report["summary"] == {
        "added": 0,
        "removed": 0,
        "changed": 1,
        "ambiguous": 0,
        "uncomparable": 0,
        "unchanged": 1,
    }
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"translation"}
    assert entry["translation"]["delta"] == pytest.approx(10.0)


def test_rotation_only_change_is_classified_as_orientation(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(
        write_gdml, placement='<rotation x="0" y="0" z="90" unit="deg"/>'
    )
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"orientation"}


def test_scale_magnitude_change_is_classified_as_scale(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(write_gdml, placement='<scale x="2" y="1" z="1"/>')
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"scale"}
    assert entry["scale"]["to"] == pytest.approx([2, 1, 1])


def test_reflection_without_a_magnitude_change_is_orientation_not_scale(write_gdml):
    # A reflection's column length is still 1, so it is a handedness change,
    # not a magnitude change -- and it must not be confused with a plain
    # 180-degree rotation, which also flips a column's sign with no
    # reflection involved at all.
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(write_gdml, placement='<scale x="-1" y="1" z="1"/>')
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"orientation"}


def test_180_degree_rotation_is_orientation_not_a_false_scale_change(write_gdml):
    # A 180-degree rotation flips a column's sign along its own axis too,
    # exactly like a reflection does; it must still be classified as
    # orientation, not misread as a scale change.
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(
        write_gdml, placement='<rotation x="0" y="0" z="180" unit="deg"/>'
    )
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"orientation"}


def test_dimension_only_change_reports_just_the_changed_parameter(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(
        write_gdml, solid='<box name="shape" x="2" y="5" z="6" lunit="mm"/>'
    )
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"dimensions"}
    assert entry["dimensions"] == {"y": {"from": 4.0, "to": 5.0, "unit": "mm"}}


def test_material_only_change_is_classified_as_material(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml, material="G4_Si")
    path_b = _placed_leaf_gdml(write_gdml, material="Galactic")
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"material"}
    material = entry["material"]
    assert (material["from"], material["to"]) == ("G4_Si", "Galactic")
    assert material["properties"]["D"] == {"from": 2.33, "to": 1e-25, "unit": "g/cm3"}


def test_solid_type_change_is_reported_without_a_dimension_comparison(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = _placed_leaf_gdml(
        write_gdml,
        solid='<tube name="shape" rmin="0" rmax="2" z="4" startphi="0" deltaphi="360" aunit="deg" lunit="mm"/>',
    )
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert _only_changed_aspects(entry) == {"solidType"}
    assert entry["solidType"] == {"from": "box", "to": "tube"}


def test_added_and_removed_placements_are_classified_independently(write_gdml):
    path_a = write_gdml(
        solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="stays"><volumeref ref="leaf"/></physvol>
  <physvol name="removed_one"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    path_b = write_gdml(
        solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="stays"><volumeref ref="leaf"/></physvol>
  <physvol name="added_one"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    report = _report(path_a, path_b)
    assert [o["path"] for o in report["removed"]] == ["world/removed_one"]
    assert [o["path"] for o in report["added"]] == ["world/added_one"]
    assert report["changed"] == []


def test_reordered_definitions_produce_no_difference(write_gdml):
    path_a = write_gdml(
        solids="""
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="1" lunit="mm"/>""",
        structure="""
<volume name="first"><materialref ref="G4_Si"/><solidref ref="a"/></volume>
<volume name="second"><materialref ref="G4_Si"/><solidref ref="b"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="one"><volumeref ref="first"/></physvol>
  <physvol name="two"><volumeref ref="second"/></physvol>
</volume>""",
    )
    path_b = write_gdml(
        solids="""
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<box name="a" x="2" y="4" z="6" lunit="mm"/>""",
        structure="""
<volume name="second"><materialref ref="G4_Si"/><solidref ref="b"/></volume>
<volume name="first"><materialref ref="G4_Si"/><solidref ref="a"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="one"><volumeref ref="first"/></physvol>
  <physvol name="two"><volumeref ref="second"/></physvol>
</volume>""",
    )
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["summary"]["added"] == 0
    assert report["summary"]["removed"] == 0
    assert report["summary"]["ambiguous"] == 0


def test_address_suffix_only_rename_produces_no_difference(write_gdml):
    path_a = write_gdml(
        solids='<box name="shape0x1" x="2" y="4" z="6" lunit="mm"/>',
        structure="""
<volume name="leaf0x1"><materialref ref="G4_Si"/><solidref ref="shape0x1"/></volume>
<volume name="world0x1"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed0x1"><volumeref ref="leaf0x1"/></physvol>
</volume>""",
        world="world0x1",
    )
    path_b = write_gdml(
        solids='<box name="shape0xAB" x="2" y="4" z="6" lunit="mm"/>',
        structure="""
<volume name="leaf0xAB"><materialref ref="G4_Si"/><solidref ref="shape0xAB"/></volume>
<volume name="world0xAB"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed0xAB"><volumeref ref="leaf0xAB"/></physvol>
</volume>""",
        world="world0xAB",
    )
    report = _report(path_a, path_b)
    assert report["summary"] == {
        "added": 0,
        "removed": 0,
        "changed": 0,
        "ambiguous": 0,
        "uncomparable": 0,
        "unchanged": 2,
    }


def test_repeated_identically_named_placements_are_ambiguous_not_guessed(write_gdml):
    structure = """
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol><volumeref ref="leaf"/><position x="0" y="0" z="0" unit="mm"/></physvol>
  <physvol><volumeref ref="leaf"/><position x="10" y="0" z="0" unit="mm"/></physvol>
</volume>"""
    path_a = write_gdml(
        solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>', structure=structure
    )
    moved_structure = structure.replace('z="0" unit="mm"/>', 'z="5" unit="mm"/>')
    path_b = write_gdml(
        solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
        structure=moved_structure,
    )
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["summary"]["ambiguous"] == 1
    (entry,) = report["ambiguous"]
    assert entry["semanticPath"] == "world/leaf"
    assert len(entry["pathsA"]) == 2
    assert len(entry["pathsB"]) == 2


def _repeated(write_gdml, positions, *, size=2, density=1.0, volumes=None):
    """Placements of "leaf", all named "p", at x positions in mm."""
    volumes = volumes or ["leaf"] * len(positions)
    placements = "".join(
        f'<physvol name="p"><volumeref ref="{volume}"/>'
        f'<position x="{x}" unit="mm"/></physvol>'
        for x, volume in zip(positions, volumes, strict=True)
    )
    return write_gdml(
        solids=f'<box name="shape" x="{size}" y="4" z="6" lunit="mm"/>'
        '<box name="fixed" x="1" y="1" z="1" lunit="mm"/>',
        materials=MIXTURE.format(density=density, h=0.112, o=0.888),
        structure=f"""
<volume name="leaf"><materialref ref="Water"/><solidref ref="shape"/></volume>
<volume name="other"><materialref ref="G4_Si"/><solidref ref="fixed"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
{placements}</volume>""",
    )


@pytest.mark.parametrize(
    "change, aspect", [({"density": 1.1}, "material"), ({"size": 3}, "dimensions")]
)
def test_repeated_placements_changed_in_place_are_changes(write_gdml, change, aspect):
    path_a = _repeated(write_gdml, [0, 10, 20])
    path_b = _repeated(write_gdml, [20, 0, 10], **change)
    report = _report(path_a, path_b)
    assert report["summary"]["ambiguous"] == 0
    assert report["complete"] is True
    assert [_only_changed_aspects(entry) for entry in report["changed"]] == [
        {aspect}
    ] * 3


def test_changed_copies_that_also_moved_stay_ambiguous(write_gdml):
    path_a = _repeated(write_gdml, [0, 10, 20, 30])
    path_b = _repeated(write_gdml, [0, 10, 25, 35], density=1.1)
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 2
    (entry,) = report["ambiguous"]
    assert (len(entry["pathsA"]), len(entry["pathsB"])) == (2, 2)
    assert report["complete"] is False


def test_copies_at_the_same_position_stay_ambiguous(write_gdml):
    path_a = _repeated(write_gdml, [0, 0, 10])
    path_b = _repeated(write_gdml, [0, 0, 10], density=1.1)
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 1
    (entry,) = report["ambiguous"]
    assert (len(entry["pathsA"]), len(entry["pathsB"])) == (2, 2)


def test_a_different_volume_at_the_same_position_is_not_the_same_copy(write_gdml):
    path_a = _repeated(write_gdml, [0, 10])
    path_b = _repeated(write_gdml, [0, 10], volumes=["other", "other"])
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["summary"]["ambiguous"] == 1


def test_identical_copies_pair_before_changed_ones(write_gdml):
    """Two volumes with one name suffix-stripped at one position: the unchanged
    one keeps its partner, so only the other is reported."""
    volumes = ["leaf", "other", "leaf"]
    path_a = _repeated(write_gdml, [0, 0, 10], volumes=volumes)
    path_b = _repeated(write_gdml, [0, 0, 10], volumes=volumes, density=1.1)
    report = _report(path_a, path_b)
    assert report["summary"]["ambiguous"] == 0
    assert report["summary"]["changed"] == 2
    assert report["summary"]["unchanged"] == 2


def test_unchanged_boolean_is_compared_completely(write_gdml):
    solids = """
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<union name="shape"><first ref="a"/><second ref="b"/></union>"""
    path_a = _placed_leaf_gdml(write_gdml, solid=solids)
    path_b = _placed_leaf_gdml(write_gdml, solid=solids)
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["summary"]["uncomparable"] == 0
    assert report["complete"] is True
    assert report["limitations"] == []


def test_tolerance_treats_small_differences_as_unchanged(write_gdml):
    path_a = _placed_leaf_gdml(
        write_gdml, placement='<position x="0" y="0" z="0" unit="mm"/>'
    )
    path_b = _placed_leaf_gdml(
        write_gdml, placement='<position x="0.0000001" y="0" z="0" unit="mm"/>'
    )
    report = _report(path_a, path_b, tolerance=1e-3)
    assert report["summary"]["changed"] == 0


# --- CLI --------------------------------------------------------------------


def test_cli_exit_code_0_for_identical_geometries(example_gdml):
    assert diff.main([str(example_gdml), str(example_gdml), "--backend", "python"]) == 0


def test_cli_exit_code_1_when_differences_are_found(write_gdml, capsys):
    path_a = _placed_leaf_gdml(write_gdml, material="G4_Si")
    path_b = _placed_leaf_gdml(write_gdml, material="Galactic")
    assert diff.main([str(path_a), str(path_b), "--backend", "python"]) == 1
    out = capsys.readouterr().out
    assert "Changed: 1" in out


def test_cli_exit_code_2_for_a_missing_file(tmp_path, example_gdml, capsys):
    missing = tmp_path / "missing.gdml"
    assert diff.main([str(missing), str(example_gdml), "--backend", "python"]) == 2
    assert "GDML file A not found" in capsys.readouterr().err


def test_cli_report_writes_the_full_json_structure(write_gdml, tmp_path):
    import json

    path_a = _placed_leaf_gdml(write_gdml, material="G4_Si")
    path_b = _placed_leaf_gdml(write_gdml, material="Galactic")
    report_path = tmp_path / "report.json"
    assert (
        diff.main(
            [
                str(path_a),
                str(path_b),
                "--backend",
                "python",
                "--report",
                str(report_path),
            ]
        )
        == 1
    )
    loaded = json.loads(report_path.read_text())
    assert loaded["summary"]["changed"] == 1
    assert loaded["changed"][0]["material"]["to"] == "Galactic"
    assert loaded["complete"] is True
    assert loaded["digestA"].startswith("sha256:")


# --- Semantic comparison independent of meshing (#88) -----------------------

POLYCONE = """<polycone name="shape" startphi="0" deltaphi="360" aunit="deg" lunit="mm">
  <zplane z="-5" rmin="0" rmax="2"/><zplane z="0" rmin="0" rmax="{r}"/>
  <zplane z="5" rmin="0" rmax="3"/></polycone>"""

BOOLEAN = """
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="{bx}" y="1" z="1" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/>
  <position name="p" x="{px}" y="0" z="0" unit="mm"/></subtraction>"""

MIXTURE = """
<element name="H" formula="H" Z="1"><atom value="1.008"/></element>
<element name="O" formula="O" Z="8"><atom value="16.00"/></element>
<material name="Water" state="liquid"><D value="{density}" unit="g/cm3"/>
  <fraction n="{h}" ref="H"/><fraction n="{o}" ref="O"/></material>"""


def test_changed_zplane_is_reported_by_its_nested_key(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml, solid=POLYCONE.format(r=4))
    path_b = _placed_leaf_gdml(write_gdml, solid=POLYCONE.format(r=4.5))
    (entry,) = _report(path_a, path_b)["changed"]
    assert entry["dimensions"] == {
        "zplane[1].rmax": {"from": 4.0, "to": 4.5, "unit": "mm"}
    }


def test_changed_boolean_operand_dimension_is_reported(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml, solid=BOOLEAN.format(bx=1, px=0))
    path_b = _placed_leaf_gdml(write_gdml, solid=BOOLEAN.format(bx=1.5, px=0))
    (entry,) = _report(path_a, path_b)["changed"]
    assert entry["dimensions"] == {"second.x": {"from": 1.0, "to": 1.5, "unit": "mm"}}


def test_changed_boolean_operand_transform_is_reported(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml, solid=BOOLEAN.format(bx=1, px=0))
    path_b = _placed_leaf_gdml(write_gdml, solid=BOOLEAN.format(bx=1, px=0.5))
    (entry,) = _report(path_a, path_b)["changed"]
    assert entry["dimensions"] == {"position.x": {"from": 0.0, "to": 0.5, "unit": "mm"}}


def test_boolean_operand_named_transform_is_resolved(write_gdml):
    inline = BOOLEAN.format(bx=1, px=2)
    named = """
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/>
  <positionref ref="shift"/></subtraction>"""
    path_a = _placed_leaf_gdml(write_gdml, solid=inline)
    path_b = write_gdml(
        solids=named,
        define='<position name="shift" x="0.2" y="0" z="0" unit="cm"/>',
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["complete"] is True


def test_same_named_material_with_changed_density_is_reported(write_gdml):
    kwargs = {"h": 0.112, "o": 0.888}
    path_a = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1"/>',
        materials=MIXTURE.format(density=1.0, **kwargs),
        structure=_WATER_STRUCTURE,
    )
    path_b = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1"/>',
        materials=MIXTURE.format(density=1.1, **kwargs),
        structure=_WATER_STRUCTURE,
    )
    (entry,) = _report(path_a, path_b)["changed"]
    assert entry["material"] == {
        "from": "Water",
        "to": "Water",
        "properties": {"D": {"from": 1.0, "to": 1.1, "unit": "g/cm3"}},
    }


def test_same_named_material_with_changed_composition_is_reported(write_gdml):
    path_a = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1"/>',
        materials=MIXTURE.format(density=1.0, h=0.112, o=0.888),
        structure=_WATER_STRUCTURE,
    )
    path_b = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1"/>',
        materials=MIXTURE.format(density=1.0, h=0.2, o=0.8),
        structure=_WATER_STRUCTURE,
    )
    (entry,) = _report(path_a, path_b)["changed"]
    properties = entry["material"]["properties"]
    assert set(properties) == {"fraction[0].n", "fraction[1].n"}


_WATER_STRUCTURE = """
<volume name="leaf"><materialref ref="Water"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>"""


def test_renamed_reordered_equivalent_definitions_produce_no_difference(write_gdml):
    """Different solid, material and element names, components and
    definitions in another order, and lengths in other units."""
    path_a = write_gdml(
        solids=POLYCONE.format(r=4),
        materials=MIXTURE.format(density=1.0, h=0.112, o=0.888),
        structure=_WATER_STRUCTURE,
    )
    renamed_solid = (
        POLYCONE.format(r=0.4)
        .replace('name="shape"', 'name="cone2"')
        .replace('lunit="mm"', 'lunit="cm"')
        .replace('z="-5"', 'z="-0.5"')
        .replace('z="5"', 'z="0.5"')
        .replace('rmax="2"', 'rmax="0.2"')
        .replace('rmax="3"', 'rmax="0.3"')
    )
    renamed_materials = """
<element name="Oxygen" formula="O" Z="8"><atom value="16.00"/></element>
<element name="Hydrogen" formula="H" Z="1"><atom value="1.008"/></element>
<material name="H2O" state="liquid"><D value="1000" unit="mg/cm3"/>
  <fraction n="0.888" ref="Oxygen"/><fraction n="0.112" ref="Hydrogen"/></material>"""
    path_b = write_gdml(
        solids=renamed_solid,
        materials=renamed_materials,
        structure=_WATER_STRUCTURE.replace('"Water"', '"H2O"').replace(
            'ref="shape"', 'ref="cone2"'
        ),
    )
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0, report["changed"]
    assert report["complete"] is True


def test_unsupported_solid_is_still_compared(write_gdml):
    # No backend meshes a hyperboloid here; it is compared all the same.
    hype = '<hype name="shape" rmin="0" rmax="{r}" inst="0" outst="0.5" z="4"/>'
    path_a = _placed_leaf_gdml(write_gdml, solid=hype.format(r=2))
    path_b = _placed_leaf_gdml(write_gdml, solid=hype.format(r=3))
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert entry["dimensions"] == {"rmax": {"from": 2.0, "to": 3.0, "unit": "mm"}}


def test_unsupported_placement_addition_is_reported(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml)
    path_b = write_gdml(
        solids="""<box name="shape" x="2" y="4" z="6" lunit="mm"/>
<hype name="ball" rmax="1" z="2"/>""",
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="extra"><materialref ref="G4_Si"/><solidref ref="ball"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
  <physvol name="new_ball"><volumeref ref="extra"/></physvol>
</volume>""",
    )
    report = _report(path_a, path_b)
    assert report["added"] == [
        {"path": "world/new_ball", "material": "G4_Si", "solidType": "hype"}
    ]


def test_dangling_boolean_operand_makes_the_comparison_incomplete(write_gdml):
    solids = """<box name="a" x="2" y="4" z="6"/>
<union name="shape"><first ref="a"/><second ref="nowhere"/></union>"""
    path_a = _placed_leaf_gdml(write_gdml, solid=solids)
    path_b = _placed_leaf_gdml(write_gdml, solid=solids)
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["summary"]["uncomparable"] == 1
    (entry,) = report["uncomparable"]
    assert "solid 'nowhere' is not defined" in entry["reasons"][0]
    assert report["complete"] is False
    assert report["coverage"]["A"]["incompleteSolids"] == ["shape"]


def test_external_material_is_compared_by_name_and_reported(write_gdml):
    path_a = _placed_leaf_gdml(write_gdml, material="G4_PbWO4")
    path_b = _placed_leaf_gdml(write_gdml, material="G4_PbWO4")
    report = _report(path_a, path_b)
    assert report["summary"]["changed"] == 0
    assert report["coverage"]["A"]["externalMaterials"] == ["G4_PbWO4"]
    assert any("compared by name only" in item for item in report["limitations"])


def test_unexpanded_replica_parameters_are_compared(write_gdml):
    def replica(width):
        return f"""
<volume name="slice"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <replicavol number="4"><volumeref ref="slice"/>
    <replicate_along_axis><direction x="1"/><width value="{width}" unit="mm"/>
    <offset value="0" unit="mm"/></replicate_along_axis></replicavol>
</volume>"""

    solid = '<box name="shape" x="2" y="4" z="6"/>'
    path_a = write_gdml(solids=solid, structure=replica(2))
    path_b = write_gdml(solids=solid, structure=replica(3))
    report = _report(path_a, path_b)
    (entry,) = report["changed"]
    assert set(entry["unexpandedDaughters"]) == {
        "replicavol[0].replicate_along_axis[0].width[0].value"
    }
    assert report["complete"] is False
    assert report["coverage"]["A"]["unexpandedConstructs"] == {"replicavol": 1}


@pytest.mark.parametrize(
    "suffixes, shift",
    [
        (["0xa", "0xb", "0xc"], 1),
        (["0x1040", "0x1080", "0x10c0"], 0),
        (["0x1040", "0x1080", "0x10c0"], 1),
    ],
)
def test_regenerated_suffixes_on_repeated_placements_pair_by_content(
    write_gdml, suffixes, shift
):
    """Same-named siblings whose address suffixes were regenerated pair by
    identical volume, content and transform; only a changed one is left,
    and as the sole remaining candidate it pairs too."""

    def structure(suffixes, shift):
        placements = "".join(
            f'<physvol name="layer{s}"><volumeref ref="leaf"/>'
            f'<position x="{10 * i + (shift if i == 2 else 0)}" unit="mm"/></physvol>'
            for i, s in enumerate(suffixes)
        )
        return f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  {placements}
</volume>"""

    solid = '<box name="shape" x="2" y="4" z="6"/>'
    path_a = write_gdml(
        solids=solid, structure=structure(["0x1000", "0x1040", "0x1080"], 0)
    )
    path_b = write_gdml(solids=solid, structure=structure(suffixes, shift))
    report = _report(path_a, path_b)
    assert report["summary"]["ambiguous"] == 0
    if not shift:
        assert report["summary"]["unchanged"] == 4
        assert report["changed"] == []
        return
    assert report["summary"]["unchanged"] == 3  # world and two layers
    (entry,) = report["changed"]
    assert (entry["pathA"], entry["pathB"]) == (
        "world/layer0x1080",
        f"world/layer{suffixes[2]}",
    )
    assert entry["translation"]["delta"] == pytest.approx(1.0)


@pytest.mark.parametrize(
    "solid, explicit",
    [
        (
            '<tube name="shape" rmax="4" z="5" deltaphi="6" {}/>',
            'rmin="0" startphi="0"',
        ),
        (
            '<box name="a" x="2" y="4" z="6"/><box name="b" x="1" y="1" z="1"/>'
            '<subtraction name="shape"><first ref="a"/><second ref="b"/>{}</subtraction>',
            '<position x="0"/><rotation y="0"/><firstposition z="0"/><firstrotation x="0"/>',
        ),
        (
            '<polycone name="shape" deltaphi="6"><zplane rmax="2" z="-1" {}/>'
            '<zplane rmax="3" z="1"/></polycone>',
            'rmin="0"',
        ),
    ],
)
def test_explicit_solid_defaults_do_not_change_geometry(write_gdml, solid, explicit):
    a = _placed_leaf_gdml(write_gdml, solid=solid.format(""))
    b = _placed_leaf_gdml(write_gdml, solid=solid.format(explicit))
    assert _report(a, b)["summary"]["unchanged"] == 2
    assert (
        build_model(a).placements[-1].content == build_model(b).placements[-1].content
    )


def test_omitted_inner_radius_is_compared_as_a_length(write_gdml):
    tube = '<tube name="shape" rmax="4" z="5" deltaphi="6" {}/>'
    a = _placed_leaf_gdml(write_gdml, solid=tube.format(""))
    b = _placed_leaf_gdml(write_gdml, solid=tube.format('rmin="1"'))
    (entry,) = _report(a, b)["changed"]
    assert entry["dimensions"] == {"rmin": {"from": 0.0, "to": 1.0, "unit": "mm"}}


def test_separate_angle_tolerance(write_gdml):
    tube = '<tube name="shape" rmax="2" z="4" deltaphi="{d}" aunit="rad"/>'
    path_a = _placed_leaf_gdml(write_gdml, solid=tube.format(d=1.0))
    path_b = _placed_leaf_gdml(write_gdml, solid=tube.format(d=1.001))
    assert _report(path_a, path_b, angle_tolerance=1e-2)["summary"]["changed"] == 0
    assert _report(path_a, path_b)["summary"]["changed"] == 1


def test_backend_and_budget_options_do_not_change_the_result(write_gdml, tmp_path):
    import json

    path_a = _placed_leaf_gdml(write_gdml, material="G4_Si")
    path_b = _placed_leaf_gdml(write_gdml, material="Galactic")
    reports = []
    for options in (
        ["--backend", "python"],
        ["--backend", "pyg4ometry", "--max-objects", "1", "--max-vertices", "3"],
    ):
        out = tmp_path / f"r{len(reports)}.json"
        assert (
            diff.main([str(path_a), str(path_b), "--report", str(out), *options]) == 1
        )
        report = json.loads(out.read_text())
        reports.append({k: report[k] for k in ("summary", "changed", "coverage")})
    assert reports[0] == reports[1]


# --- Nothing is left out of the result without a word ------------------------


def test_an_undefined_part_of_a_nested_material_is_incomplete(write_gdml):
    """The gap is two levels down, inside a mixture's own mixture."""
    materials = """
<material name="inner"><D value="1" unit="g/cm3"/><fraction n="1" ref="{}"/></material>
<material name="outer"><D value="2" unit="g/cm3"/><fraction n="1" ref="inner"/></material>
"""
    paths = {
        ref: write_gdml(
            solids='<box name="shape" x="2" y="4" z="6"/>',
            materials=materials.format(ref),
            structure="""
<volume name="leaf"><materialref ref="outer"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol></volume>""",
        )
        for ref in ("G4_Si", "nowhere")
    }
    assert _report(paths["G4_Si"], paths["G4_Si"])["complete"]
    report = _report(paths["nowhere"], paths["nowhere"])
    assert not report["complete"]
    (entry,) = report["uncomparable"]
    assert any("'nowhere' is not defined" in reason for reason in entry["reasons"])


def _unexpanded(write_gdml, daughters):
    """The reported differences of two worlds with daughters that no part of
    the program expands."""
    paths = [
        write_gdml(
            solids='<box name="shape" x="2" y="4" z="6"/>',
            structure=f"""
<volume name="7"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="7.0"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  {text}</volume>""",
        )
        for text in daughters
    ]
    report = _report(*paths)
    assert not report["complete"]
    return [entry["unexpandedDaughters"] for entry in report["changed"]]


def _replica(width, ref="7"):
    return (
        f'<replicavol number="4"><volumeref ref="{ref}"/><replicate_along_axis>'
        f'<direction x="1"/><width value="{width}" unit="mm"/>'
        '<offset value="0" unit="mm"/></replicate_along_axis></replicavol>'
    )


@pytest.mark.parametrize("changed", [0, 1])
def test_each_of_two_unexpanded_daughters_is_compared(write_gdml, changed):
    widths = [3, 3]
    widths[changed] = 5
    before = _replica(3) * 2
    after = "".join(_replica(w) for w in widths)
    (difference,) = _unexpanded(write_gdml, [before, after])
    key = f"replicavol[{changed}].replicate_along_axis[0].width[0].value"
    assert difference == {key: {"from": 3.0, "to": 5.0, "unit": ""}}


@pytest.mark.parametrize("changed", [0, 1])
def test_repeated_children_of_an_unexpanded_daughter_are_compared(write_gdml, changed):
    def parameterised(xs):
        entries = "".join(
            f'<parameters number="{i}"><position x="{x}"/></parameters>'
            for i, x in enumerate(xs, 1)
        )
        return (
            '<paramvol ncopies="2"><volumeref ref="7"/><parameterised_position_size>'
            f"{entries}</parameterised_position_size></paramvol>"
        )

    xs = [1, 2]
    xs[changed] = 9
    (difference,) = _unexpanded(write_gdml, [parameterised([1, 2]), parameterised(xs)])
    key = f"paramvol[0].parameterised_position_size[0].parameters[{changed}]"
    assert list(difference) == [f"{key}.position[0].x"]


def test_references_are_names_even_when_they_look_like_numbers(write_gdml):
    (difference,) = _unexpanded(write_gdml, [_replica(3, "7"), _replica(3, "7.0")])
    assert difference == {
        "replicavol[0].volumeref[0].ref": {"from": "7", "to": "7.0", "unit": ""}
    }


def test_values_are_compared_by_kind():
    tolerances = {"length": 0.5, "angle": 0.1, "relative": 0.01}

    def differs(a, b):
        return "k" in compare_values(
            {} if a is None else {"k": a}, {} if b is None else {"k": b}, tolerances
        )

    # Lengths and angles by absolute difference, up to and including the limit.
    assert not differs(("length", 1.0), ("length", 1.5))
    assert differs(("length", 1.0), ("length", 1.75))
    assert not differs(("length", 1000.0), ("length", 1000.5))
    assert differs(("angle", 1.0), ("angle", 1.5))
    # Numbers by relative difference.
    assert not differs(("number", 1000.0), ("number", 1009.0))
    assert differs(("number", 0.001), ("number", 0.002))
    # Text exactly, and never like a number.
    assert differs(("text", "1"), ("text", "1.0"))
    assert differs(("text", "1"), ("number", 1.0))
    # Values of different kinds are never the same.
    assert differs(("length", 1.0), ("number", 1.0))
    # A value that only one side has.
    assert differs(None, ("length", 0.0))
    assert differs(("length", 0.0), None)


def test_a_value_on_only_one_side_changes_the_structure(write_gdml):
    third = '<zplane rmin="0" rmax="4" z="9"/>'
    solid = (
        '<polycone name="shape" deltaphi="6.283185307179586">'
        '<zplane rmin="0" rmax="4" z="-5"/><zplane rmin="0" rmax="4" z="5"/>'
        "{}</polycone>"
    )
    path_a = _placed_leaf_gdml(write_gdml, solid=solid.format(""))
    path_b = _placed_leaf_gdml(write_gdml, solid=solid.format(third))
    (entry,) = _report(path_a, path_b)["changed"]
    assert "dimensions" not in entry
    assert entry["solidStructure"]["zplane[2].z"]["from"] is None
    assert entry["solidStructure"]["zplane[2].z"]["to"] == 9.0


@pytest.mark.parametrize("missing", ["A", "B"])
def test_a_material_defined_in_only_one_file_is_uncomparable(write_gdml, missing):
    def write(defined):
        return write_gdml(
            materials='<material name="G4_PbWO4" Z="50"><D value="8.28"/>'
            '<atom value="100"/></material>'
            if defined
            else "",
            solids='<box name="shape" x="2" y="4" z="6"/>',
            structure="""
<volume name="leaf"><materialref ref="G4_PbWO4"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol></volume>""",
        )

    report = _report(write(missing != "A"), write(missing != "B"))
    assert not report["complete"]
    assert report["changed"] == []
    (entry,) = report["uncomparable"]
    assert entry["reasons"] == [
        f"material 'G4_PbWO4' is defined in only one file (not in {missing}); "
        "its content was not compared"
    ]


@pytest.mark.parametrize(
    "bucket", [None, "added", "removed", "changed", "ambiguous", "uncomparable"]
)
def test_the_summary_claims_no_differences_only_without_any(
    example_gdml, capsys, bucket
):
    report = _report(example_gdml, example_gdml)
    if bucket:
        report["summary"][bucket] = 1
        report["complete"] = bucket not in {"ambiguous", "uncomparable"}
    diff.print_summary(report)
    out = capsys.readouterr().out
    assert ("No differences" in out) is (bucket in {None, "uncomparable"})
    assert ("Comparison incomplete" in out) is (bucket in {"ambiguous", "uncomparable"})
    assert ("group(s) were not paired" in out) is (bucket == "ambiguous")
    assert ("some fields could not be compared" in out) is (bucket == "uncomparable")
