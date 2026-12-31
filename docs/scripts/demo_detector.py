"""Write the synthetic detector of the documentation screenshots.

It is invented for the pictures: a small collider detector with a silicon
tracker, two calorimeters, a coil and muon chambers. It is not a model of a
real experiment.

    python docs/scripts/demo_detector.py demo-detector.gdml
    python docs/scripts/demo_detector.py --changed demo-detector-changed.gdml
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

MATERIALS = {
    # name: (Z, density in g/cm3, A)
    "Vacuum": (1, 1e-25, 1.01),
    "Beryllium": (4, 1.848, 9.012),
    "Silicon": (14, 2.33, 28.0855),
    "Tungstate": (74, 8.28, 183.84),
    "Brass": (29, 8.53, 63.546),
    "Aluminium": (13, 2.699, 26.98),
    "MuonGas": (18, 0.0018, 39.95),
}


class Writer:
    def __init__(self) -> None:
        self.solids: list[str] = []
        self.volumes: list[str] = []
        self.placements: list[str] = []

    def volume(self, name: str, material: str, solid: str) -> None:
        """One volume with its own solid; ``solid`` is the tag and its sizes."""
        tag, sizes = solid.split(" ", 1)
        self.solids.append(
            f'<{tag} name="{name}_solid" {sizes} lunit="mm" aunit="deg"/>'
        )
        self.volumes.append(
            f'<volume name="{name}"><materialref ref="{material}"/>'
            f'<solidref ref="{name}_solid"/></volume>'
        )

    def place(
        self,
        volume: str,
        name: str,
        position: tuple[float, float, float] = (0, 0, 0),
        rotation: tuple[float, float, float] = (0, 0, 0),
    ) -> None:
        x, y, z = position
        a, b, c = rotation
        self.placements.append(
            f'<physvol name="{name}"><volumeref ref="{volume}"/>'
            f'<position name="{name}_position" x="{x:.4f}" y="{y:.4f}" z="{z:.4f}" unit="mm"/>'
            f'<rotation name="{name}_rotation" x="{a:.4f}" y="{b:.4f}" z="{c:.4f}" unit="deg"/></physvol>'
        )

    def ring(self, volume: str, name: str, count: int, radius: float, tilt: float = 0):
        """Copies around the beam axis whose x axis points outwards."""
        for i in range(count):
            phi = 360 * (i + 0.5) / count
            x = radius * math.cos(math.radians(phi))
            y = radius * math.sin(math.radians(phi))
            # GDML gives the rotation of the mother frame, hence the sign.
            self.place(volume, f"{name}_{i + 1}", (x, y, 0), (0, 0, -(phi + tilt)))

    def text(self) -> str:
        materials = "\n".join(
            f'<material name="{name}" Z="{z}"><D value="{density}" unit="g/cm3"/>'
            f'<atom value="{a}"/></material>'
            for name, (z, density, a) in MATERIALS.items()
        )
        return "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                "<!-- Synthetic detector, see docs/scripts/demo_detector.py. -->",
                f"<gdml>\n<materials>\n{materials}\n</materials>",
                '<solids>\n<box name="world_box" x="6000" y="6000" z="6000" lunit="mm"/>',
                *self.solids,
                "</solids>\n<structure>",
                *self.volumes,
                '<volume name="world"><materialref ref="Vacuum"/>'
                '<solidref ref="world_box"/>',
                *self.placements,
                "</volume>\n</structure>",
                '<setup name="Default" version="1.0"><world ref="world"/></setup>',
                "</gdml>\n",
            ]
        )


def demo_detector(changed: bool = False) -> str:
    """The GDML text; ``changed`` is a second version for the comparison."""
    out = Writer()
    out.volume(
        "beam_pipe", "Beryllium", 'tube rmin="22" rmax="24" z="3600" deltaphi="360"'
    )
    out.place("beam_pipe", "beam_pipe")

    layers = [(60, 14, 31, 560), (120, 26, 34, 560), (250, 24, 72, 1100)]
    layers += [(400, 38, 72, 1100), (550, 52, 72, 1100)]
    for number, (radius, count, width, length) in enumerate(layers, start=1):
        if changed and number == 4:
            radius, count = 430, 40
        name = f"tracker_layer{number}"
        out.volume(name, "Silicon", f'box x="4" y="{width}" z="{length}"')
        out.ring(name, name, count, radius, tilt=12)
    for number, z in enumerate((660, 780, 920), start=1):
        name = f"tracker_disk{number}"
        out.volume(name, "Silicon", 'tube rmin="70" rmax="570" z="5" deltaphi="28.5"')
        for side, sign in (("plus", 1), ("minus", -1)):
            for i in range(12):
                out.place(
                    name, f"{name}_{side}_{i + 1}", (0, 0, sign * z), (0, 0, -30 * i)
                )

    def calorimeter(
        name: str, material: str, count: int, inner: float, outer: float, z: float
    ):
        """Wedges with small gaps, so that the segments can be seen."""
        step = 360 / count
        out.volume(
            name,
            material,
            f'tube rmin="{inner}" rmax="{outer}" z="{z}" startphi="0" deltaphi="{step - 0.7:.3f}"',
        )
        for i in range(count):
            out.place(name, f"{name}_{i + 1}", (0, 0, 0), (0, 0, -step * i))

    calorimeter("ecal_barrel", "Tungstate", 36, 640, 800, 2000)
    calorimeter("hcal_barrel", "Brass", 18, 840, 1240, 2100)
    out.volume(
        "ecal_endcap", "Tungstate", 'tube rmin="90" rmax="790" z="160" deltaphi="360"'
    )
    out.volume(
        "hcal_endcap", "Brass", 'tube rmin="110" rmax="1230" z="380" deltaphi="360"'
    )
    shift = 40 if changed else 0
    for side, sign in (("plus", 1), ("minus", -1)):
        out.place("ecal_endcap", f"ecal_endcap_{side}", (0, 0, sign * 1100))
        out.place("hcal_endcap", f"hcal_endcap_{side}", (0, 0, sign * (1400 + shift)))
    if not changed:
        out.volume(
            "coil", "Aluminium", 'tube rmin="1290" rmax="1390" z="2700" deltaphi="360"'
        )
        out.place("coil", "coil")
    out.volume("muon_chamber", "MuonGas", 'box x="70" y="780" z="2600"')
    out.ring("muon_chamber", "muon_chamber", 12, 1580)
    return out.text()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("--changed", action="store_true", help="the second version")
    args = parser.parse_args()
    args.output.write_text(demo_detector(args.changed), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
