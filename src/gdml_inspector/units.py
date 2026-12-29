"""Geant4's units and the names its GDML expressions know.

Geant4 has two lists. A ``unit``, ``lunit`` or ``aunit`` attribute is looked up
in its units table (``G4UnitsTable.cc``); a name in an expression comes from
the CLHEP evaluator (``setStdMath.cc``, ``setSystemOfUnits.cc``). They mostly
agree, but ``Ang`` is only in the first and ``micron`` only in the second.

Values are in Geant4's internal units: mm, ns, MeV, positron charge, kelvin,
mole, candela and radian. ``tests/geant4_units.py`` holds the values printed by
Geant4 itself.
"""

from __future__ import annotations

import math

_M = 1e3
_CM = 10.0
_S = 1e9
_EV = 1e-6
_J = _EV / 1.602176634e-19
_C = 1 / 1.602176634e-19
_KG = _J * _S**2 / _M**2
_G = 1e-3 * _KG
_A = _C / _S
_V = _J / _C
_W = _J / _S
_N = _J / _M
_PA = _N / _M**2
_F = _C / _V
_T = _V * _S / _M**2
_WB = _V * _S
_BARN = 1e-28 * _M**2
_L = 1e-3 * _M**3
_DEG = math.pi / 180
_BQ = 1 / _S
_GY = _J / _KG

# (names in expressions, names in unit attributes, value)
_Rows = tuple[tuple[str, str, float], ...]
# The factors of lengths are calculated as in Geant4, so that the last digit agrees:
# solid_checks.py depends on it.
_LENGTHS: _Rows = (
    ("parsec pc", "parsec pc", 3.0856775807e16 * _M),
    ("kilometer km", "kilometer km", 1e3 * _M),
    ("meter metre m", "meter m", _M),
    ("decimeter", "", 1e-1 * _M),
    ("centimeter cm", "centimeter cm", _CM),
    ("millimeter mm", "millimeter mm", 1.0),
    ("micrometer micron um", "micrometer um", 1e-3),
    ("nanometer nm", "nanometer nm", 1e-9 * _M),
    ("angstrom", "angstrom Ang", 1e-10 * _M),
    ("fermi", "fermi fm", 1e-12),
)
_ANGLES: _Rows = (
    ("radian rad", "radian rad", 1.0),
    ("milliradian mrad", "milliradian mrad", 1e-3),
    ("degree deg", "degree deg", _DEG),
)
_OTHERS: _Rows = (
    ("steradian sr", "steradian sr", 1.0),
    ("", "millisteradian msr", 1e-3),
    ("km2", "kilometer2 km2", 1e6 * _M**2),
    ("m2", "meter2 m2", _M**2),
    ("cm2", "centimeter2 cm2", _CM**2),
    ("mm2", "millimeter2 mm2", 1.0),
    ("barn", "barn", _BARN),
    ("millibarn mbarn", "millibarn mbarn", 1e-3 * _BARN),
    ("microbarn", "microbarn mubarn", 1e-6 * _BARN),
    ("nanobarn", "nanobarn nbarn", 1e-9 * _BARN),
    ("picobarn", "picobarn pbarn", 1e-12 * _BARN),
    ("km3", "kilometer3 km3", 1e9 * _M**3),
    ("m3", "meter3 m3", _M**3),
    ("cm3 cc", "centimeter3 cm3", _CM**3),
    ("mm3", "millimeter3 mm3", 1.0),
    ("liter litre L", "liter L", _L),
    ("", "dL", 1e-1 * _L),
    ("centiliter cL", "cL", 1e-2 * _L),
    ("milliliter mL", "mL", 1e-3 * _L),
    ("diopter dioptre dpt", "", 1 / _M),
    ("second s", "second s", _S),
    ("millisecond ms", "millisecond ms", 1e-3 * _S),
    ("microsecond us", "microsecond us", 1e-6 * _S),
    ("nanosecond ns", "nanosecond ns", 1.0),
    ("picosecond ps", "picosecond ps", 1e-3),
    ("minute", "minute min", 60 * _S),
    ("hour", "hour h", 3600 * _S),
    ("day", "day d", 86400 * _S),
    ("year", "year y", 365 * 86400 * _S),
    ("hertz Hz", "hertz Hz", 1 / _S),
    ("kilohertz kHz", "kilohertz kHz", 1e3 / _S),
    ("megahertz MHz", "megahertz MHz", 1e6 / _S),
    ("", "cm/ns", _CM),
    ("", "mm/ns", 1.0),
    ("", "cm/us", 1e-3 * _CM),
    ("", "km/s", 1e3 * _M / _S),
    ("", "cm/ms", 1e-6 * _CM),
    ("", "m/s", _M / _S),
    ("", "cm/s", _CM / _S),
    ("", "mm/s", 1 / _S),
    ("", "eplus e+", 1.0),
    ("coulomb C", "coulomb C", _C),
    ("electronvolt eV", "electronvolt eV eV/c", _EV),
    ("millielectronvolt", "millielectronVolt meV", 1e-3 * _EV),
    ("kiloelectronvolt keV", "kiloelectronvolt keV keV/c", 1e3 * _EV),
    ("megaelectronvolt MeV", "megaelectronvolt MeV MeV/c", 1e6 * _EV),
    ("gigaelectronvolt GeV", "gigaelectronvolt GeV GeV/c", 1e9 * _EV),
    ("teraelectronvolt TeV", "teraelectronvolt TeV TeV/c", 1e12 * _EV),
    ("petaelectronvolt PeV", "petaelectronvolt PeV", 1e15 * _EV),
    ("joule J", "joule J", _J),
    ("kilojoule kJ", "", 1e3 * _J),
    ("megajoule MJ", "", 1e6 * _J),
    ("gigajoule GJ", "", 1e9 * _J),
    ("", "GeV/cm", 1e9 * _EV / _CM),
    ("", "MeV/cm", 1e6 * _EV / _CM),
    ("", "keV/cm", 1e3 * _EV / _CM),
    ("", "eV/cm", _EV / _CM),
    ("milligram mg", "milligram mg", 1e-3 * _G),
    ("gram g", "gram g", _G),
    ("kilogram kg", "kilogram kg", _KG),
    ("", "g/cm3", _G / _CM**3),
    ("", "mg/cm3", 1e-3 * _G / _CM**3),
    ("", "kg/m3", _KG / _M**3),
    ("", "g/cm2", _G / _CM**2),
    ("", "mg/cm2", 1e-3 * _G / _CM**2),
    ("", "kg/cm2", _KG / _CM**2),
    ("", "cm2/g", _CM**2 / _G),
    ("", "eV*cm2/g", _EV * _CM**2 / _G),
    ("", "keV*cm2/g", 1e3 * _EV * _CM**2 / _G),
    ("", "MeV*cm2/g", 1e6 * _EV * _CM**2 / _G),
    ("", "GeV*cm2/g", 1e9 * _EV * _CM**2 / _G),
    ("watt W", "watt W", _W),
    ("kilowatt kW", "", 1e3 * _W),
    ("megawatt MW", "", 1e6 * _W),
    ("gigawatt GW", "", 1e9 * _W),
    ("newton N", "newton N", _N),
    ("kilonewton kN", "", 1e3 * _N),
    ("pascal Pa", "pascal Pa", _PA),
    ("bar", "bar", 1e5 * _PA),
    ("kilobar kbar", "", 1e8 * _PA),
    ("millibar mbar", "", 1e2 * _PA),
    ("atmosphere atm", "atmosphere atm", 101325 * _PA),
    ("ampere amp A", "ampere A", _A),
    ("milliampere mA", "milliampere mA", 1e-3 * _A),
    ("microampere", "microampere muA", 1e-6 * _A),
    ("nanoampere", "nanoampere nA", 1e-9 * _A),
    ("volt V", "volt V", _V),
    ("kilovolt kV", "kilovolt kV", 1e3 * _V),
    ("megavolt MV", "megavolt MV", 1e6 * _V),
    ("", "volt/m V/m", _V / _M),
    ("", "kilovolt/m kV/m", 1e3 * _V / _M),
    ("", "megavolt/m MV/m", 1e6 * _V / _M),
    ("ohm", "", _V / _A),
    ("siemens S", "", _A / _V),
    ("farad F", "", _F),
    ("millifarad mF", "", 1e-3 * _F),
    ("microfarad uF", "", 1e-6 * _F),
    ("nanofarad nF", "", 1e-9 * _F),
    ("picofarad pF", "", 1e-12 * _F),
    ("henry H", "", _WB / _A),
    ("weber Wb", "weber Wb", _WB),
    ("tesla T", "tesla T", _T),
    ("kilogauss kGs", "kilogauss kG", 1e-1 * _T),
    ("gauss Gs", "gauss G", 1e-4 * _T),
    ("kelvin K", "kelvin K", 1.0),
    ("mole mol", "mole mol", 1.0),
    ("", "g/mole g/mol", _G),
    ("candela cd lumen lm", "", 1.0),
    ("lux lx", "", 1 / _M**2),
    ("becquerel Bq", "becquerel Bq", _BQ),
    ("kilobecquerel kBq", "", 1e3 * _BQ),
    ("megabecquerel MBq", "", 1e6 * _BQ),
    ("gigabecquerel GBq", "", 1e9 * _BQ),
    ("curie Ci", "curie Ci", 3.7e10 * _BQ),
    ("millicurie mCi", "", 3.7e7 * _BQ),
    ("microcurie uCi", "", 3.7e4 * _BQ),
    ("gray Gy sievert Sv", "gray Gy", _GY),
    ("kilogray", "", 1e3 * _GY),
    ("milligray", "", 1e-3 * _GY),
    ("microgray", "", 1e-6 * _GY),
)


def _attribute_units(rows: _Rows) -> dict[str | None, float]:
    return {name: value for _, names, value in rows for name in names.split()}


# What a missing or empty unit attribute means: mm and, as in Geant4, radians.
_NO_UNIT: dict[str | None, float] = {None: 1.0, "": 1.0}
LEN_UNITS = _NO_UNIT | _attribute_units(_LENGTHS)
ANGLE_UNITS = _NO_UNIT | _attribute_units(_ANGLES)
# A <quantity> may have any unit.
QUANTITY_UNITS = LEN_UNITS | ANGLE_UNITS | _attribute_units(_OTHERS)
# Names every GDML expression can use without defining them.
PREDEFINED = {
    "pi": math.pi,
    "e": math.e,
    "gamma": 0.577215664901532861,
} | {
    name: value
    for names, _, value in _LENGTHS + _ANGLES + _OTHERS
    for name in names.split()
}
