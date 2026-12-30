"""What the installed distribution tells PyPI, pip and type checkers.

These tests read the installed package, not pyproject.toml. CI also runs them on
the package built from the sdist.
"""

import dataclasses
import typing
from importlib.metadata import metadata
from importlib.resources import files

from gdml_inspector import api

METADATA = metadata("gdml-inspector")


def test_the_package_is_marked_as_typed():
    assert files("gdml_inspector").joinpath("py.typed").is_file()


def test_the_public_api_has_no_any_in_its_types():
    """py.typed promises types for everything that a user gets from the API."""
    seen = set()

    def check(annotation, where):
        assert annotation is not typing.Any, where
        # A bare list or dict has Any elements.
        assert annotation not in (list, dict, tuple, set, frozenset), where
        for argument in typing.get_args(annotation):
            check(argument, where)
        if dataclasses.is_dataclass(annotation) and annotation not in seen:
            seen.add(annotation)
            for name, hint in typing.get_type_hints(annotation).items():
                check(hint, f"{annotation.__name__}.{name}")

    for function in (api.Geometry.load, api.world_triangles):
        hints = typing.get_type_hints(function)
        assert "return" in hints
        for name, hint in hints.items():
            check(hint, f"{function.__qualname__}: {name}")
    assert {"Geometry", "Placement", "Mesh", "Bounds", "Diagnostic"} == {
        cls.__name__ for cls in seen
    }


def test_classifiers_name_the_supported_python_versions():
    prefix = "Programming Language :: Python :: 3."
    minors = [
        int(classifier.removeprefix(prefix))
        for classifier in METADATA.get_all("Classifier", [])
        if classifier.startswith(prefix)
    ]
    assert minors == list(range(10, 15))
    assert METADATA["Requires-Python"] == f">=3.{minors[0]}"


def test_the_licence_is_given_once_as_an_spdx_expression():
    # PEP 639 deprecates licence classifiers in favour of the expression.
    assert METADATA["License-Expression"] == "BSD-3-Clause"
    classifiers = METADATA.get_all("Classifier", [])
    assert classifiers
    assert not [c for c in classifiers if c.startswith("License ::")]


def test_project_urls_lead_to_the_documentation_and_the_changelog():
    urls = dict(url.split(", ", 1) for url in METADATA.get_all("Project-URL", []))
    repository = urls["Repository"]
    assert urls == {
        "Repository": repository,
        "Documentation": f"{repository}/blob/main/docs/README.md",
        "Changelog": f"{repository}/blob/main/CHANGELOG.md",
        "Issues": f"{repository}/issues",
    }


def test_the_backend_extra_excludes_versions_without_mesh_export():
    # pyg4ometry's meshes have writeOff(), which the backend needs, since 1.2.2.
    (requirement,) = METADATA.get_all("Requires-Dist", [])
    assert requirement.split(";")[0].strip() == "pyg4ometry>=1.2.2"
