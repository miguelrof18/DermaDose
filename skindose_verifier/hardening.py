"""Beam hardening by the table: spectral ratio of the surface factor B*f.

The surface-factor tables describe the beam at the tube exit (event kVp, aluminium and copper
as a proxy of the incident spectrum). A ray that crosses the table and mattress arrives with
a harder beam. Extending the aluminium axis of the tables to cover it is not possible in
general (the published and derived families end a few tenths of a millimetre above the base),
so the correction is a ratio computed with the same spectral method that derived the tables
(Benmakhlouf Eq. 13 with SpekPy spectra):

    R = C(spectrum after base filtration + t_eq/cos(theta) Al) / C(spectrum after base filtration)

with C = <B(E) f(E)>_K at the local field side. Numerator and denominator come from the same
method, so its absolute bias cancels. The table does not change the transmission T, which stays
as configured; it only records the transmission that the same spectra imply, so the two can be
compared.

The table is Al-equivalent: tabletop and mattress are represented by `equivalent_al_mm` of
aluminium at normal incidence, with a planar slab path t/cos(theta). Equivalence is declared at
one radiation quality by the manufacturer and is approximate at others.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from .domain import InputError
from .heel import _grid_sha256, _increasing, _spekpy_version, write_table
from .spectral import generate_spectrum, integrate_spectrum

SCHEMA_VERSION = 1
AXES = ("kvp", "filtration_mm_cu", "base_al_mm", "field_side_cm", "extra_al_mm")
ANGLE_CAP_DEG = 80.  # same as the slab angular model: constant beyond it
CONFIG_KEYS = {"table", "equivalent_al_mm", "equivalent_al_source"}
LIMITATIONS = [
    "Only B and f are corrected; the transmission T stays as configured and is not derived from the spectrum.",
    "Table and mattress as a planar aluminium-equivalent slab; the equivalence holds at the declared quality only.",
    "Field side taken at the local axial depth, as in the surface-factor provider.",
    "Valid for the anode angle and base filtration recorded in the table; regenerate for another tube.",
]


def generate_table(kvps, cu_mm, field_sides_cm, base_al_mm, extra_al_mm, *, anode_angle_deg, dk_kev=.5):
    """Compute the hardening table with SpekPy spectra. Slow for fine grids; run once per tube."""
    axes = {"kvp": _increasing(kvps, "kvp"), "filtration_mm_cu": _increasing(cu_mm, "filtration_mm_cu", non_negative=True),
            "base_al_mm": _increasing(base_al_mm, "base_al_mm", non_negative=True),
            "field_side_cm": _increasing(field_sides_cm, "field_side_cm"),
            "extra_al_mm": _increasing(extra_al_mm, "extra_al_mm", contains_zero=True, non_negative=True)}
    shape = tuple(len(axes[name]) for name in AXES)
    ratio, transmission = np.empty(shape), np.empty(shape)
    zero = int(np.flatnonzero(axes["extra_al_mm"] == 0.)[0])
    for i, kvp in enumerate(axes["kvp"]):
        for j, cu in enumerate(axes["filtration_mm_cu"]):
            for k, base in enumerate(axes["base_al_mm"]):
                reference = generate_spectrum(float(kvp), float(base), float(cu), anode_angle_deg=anode_angle_deg, dk_kev=dk_kev)
                e0, phi0, mu0, _ = reference
                kerma0 = float(np.sum(e0*phi0*mu0))
                c0 = [integrate_spectrum(e0, phi0, mu0, float(s), bin_width_kev=dk_kev)["combined_factor"]
                      for s in axes["field_side_cm"]]
                for m, extra in enumerate(axes["extra_al_mm"]):
                    e, phi, mu, _ = reference if m == zero else generate_spectrum(
                        float(kvp), float(base)+float(extra), float(cu), anode_angle_deg=anode_angle_deg, dk_kev=dk_kev)
                    transmission[i, j, k, :, m] = float(np.sum(e*phi*mu))/kerma0
                    for n, side in enumerate(axes["field_side_cm"]):
                        c = integrate_spectrum(e, phi, mu, float(side), bin_width_kev=dk_kev)["combined_factor"]
                        ratio[i, j, k, n, m] = c/c0[n]
    for grid in (ratio, transmission):
        if not np.all(np.isfinite(grid)) or np.any(grid <= 0):
            raise InputError("Tabla de endurecimiento no finita o no positiva.")
    index = (slice(None),)*4+(zero,)
    if not (np.allclose(ratio[index], 1., rtol=0., atol=1e-12) and np.allclose(transmission[index], 1., rtol=0., atol=1e-12)):
        raise InputError("Sin aluminio extra el cociente debe valer 1.")
    return {
        "schema_version": SCHEMA_VERSION, "identifier": "TABLE-HARDENING-SPEKPY-EQ13",
        "axes": {name: axes[name].tolist() for name in AXES},
        "grids": {"bf_ratio": ratio.tolist(), "kerma_transmission": transmission.tolist()},
        "audit": {"generator": "SpekPy", "version": _spekpy_version(), "anode_angle_deg": float(anode_angle_deg),
                  "dk_kev": float(dk_kev), "method": "Benmakhlouf Eq. 13 on the monoenergetic table (spectral.integrate_spectrum)",
                  "definition": {"bf_ratio": "C(harder spectrum)/C(base spectrum), C = <B f>_K",
                                 "kerma_transmission": "air kerma after the extra aluminium / before it"},
                  "grid_sha256": {"bf_ratio": _grid_sha256(ratio), "kerma_transmission": _grid_sha256(transmission)},
                  "limitations": LIMITATIONS, "measured": False},
    }


class HardeningModel:
    """Ratio of B*f for rays that cross the table, from a table and a declared aluminium equivalent."""

    def __init__(self, table: dict, *, equivalent_al_mm: float, equivalent_al_source: str, table_path: str = ""):
        if table.get("schema_version") != SCHEMA_VERSION:
            raise InputError(f"Tabla de endurecimiento: versión de esquema no admitida ({table.get('schema_version')!r}).")
        axes = table.get("axes", {})
        if set(axes) != set(AXES):
            raise InputError(f"Tabla de endurecimiento: se requieren los ejes {AXES}.")
        self.axes = {name: _increasing(axes[name], name, contains_zero=name == "extra_al_mm",
                                       non_negative=name in ("filtration_mm_cu", "base_al_mm", "extra_al_mm")) for name in AXES}
        shape = tuple(len(self.axes[name]) for name in AXES)
        audit, grids = table.get("audit", {}), table.get("grids", {})
        if set(grids) != {"bf_ratio", "kerma_transmission"}:
            raise InputError("Tabla de endurecimiento: faltan bf_ratio o kerma_transmission.")
        arrays = {}
        for name, values in grids.items():
            grid = np.asarray(values, dtype=float)
            if grid.shape != shape or not np.all(np.isfinite(grid)) or np.any(grid <= 0):
                raise InputError(f"Tabla de endurecimiento: dimensiones o valores inválidos en {name}.")
            if audit.get("grid_sha256", {}).get(name) != _grid_sha256(grid):
                raise InputError("Tabla de endurecimiento: la suma de comprobación no coincide; la tabla se ha modificado.")
            if not np.allclose(grid[(slice(None),)*4+(0,)], 1., rtol=0., atol=1e-6):
                raise InputError(f"Tabla de endurecimiento: {name} no vale 1 sin aluminio extra.")
            arrays[name] = grid
        try:
            equivalent = float(equivalent_al_mm)
        except (TypeError, ValueError) as exc:
            raise InputError("equivalent_al_mm inválido.") from exc
        if not (math.isfinite(equivalent) and equivalent > 0) or not str(equivalent_al_source).strip():
            raise InputError("table_hardening: equivalent_al_mm positivo y su procedencia son obligatorios.")
        self.equivalent_al_mm, self.equivalent_al_source, self.table_path, self._audit = equivalent, str(equivalent_al_source), table_path, audit
        nodes = tuple(self.axes[name] for name in AXES)
        self._ratio = RegularGridInterpolator(nodes, arrays["bf_ratio"], bounds_error=True)
        self._transmission = RegularGridInterpolator(nodes, arrays["kerma_transmission"], bounds_error=True)

    @classmethod
    def from_config(cls, block: dict, *, base_directory: Path = Path(".")) -> "HardeningModel":
        if not isinstance(block, dict) or set(block) - CONFIG_KEYS - {"comment", "_comment"}:
            raise InputError(f"table_hardening: claves admitidas {sorted(CONFIG_KEYS)}.")
        missing = sorted(CONFIG_KEYS - set(block))
        if missing:
            raise InputError("table_hardening: falta " + ", ".join(missing) + ". El aluminio equivalente de la mesa no se "
                             "supone: debe declararse con su procedencia.")
        path = Path(block["table"])
        path = path if path.is_absolute() else Path(base_directory)/path
        if not path.is_file():
            raise InputError("table_hardening: la tabla de endurecimiento no existe junto a la configuración.")
        try:
            table = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise InputError(f"table_hardening: no se pudo leer la tabla: {exc}") from exc
        return cls(table, equivalent_al_mm=block["equivalent_al_mm"], equivalent_al_source=block["equivalent_al_source"],
                   table_path=str(path))

    def extra_al_mm(self, table_angle_deg) -> np.ndarray:
        """Aluminium path t/cos(theta), with the angle capped like the slab transmission model."""
        angle = np.minimum(np.asarray(table_angle_deg, dtype=float), ANGLE_CAP_DEG)
        return self.equivalent_al_mm/np.cos(np.radians(angle))

    def evaluate(self, *, kvp: float, filtration_mm_cu: float, base_al_mm: float, field_side_cm, table_angle_deg):
        """Return (B*f ratio, implied kerma transmission) for each ray that crosses the table."""
        side = np.asarray(field_side_cm, dtype=float)
        extra = self.extra_al_mm(table_angle_deg)
        shape = np.broadcast(side, extra).shape
        points = np.stack([np.full(shape, float(kvp)), np.full(shape, float(filtration_mm_cu)), np.full(shape, float(base_al_mm)),
                           np.broadcast_to(side, shape), np.broadcast_to(extra, shape)], axis=-1).reshape(-1, len(AXES))
        if not np.all(np.isfinite(points)):
            raise InputError("Endurecimiento: argumento no finito.")
        try:
            return self._ratio(points).reshape(shape), self._transmission(points).reshape(shape)
        except ValueError as exc:
            raise InputError("Endurecimiento por mesa: fuera del rango calculado; no se extrapola. "
                             "Regenere la tabla con ejes más amplios (aluminio extra hasta "
                             f"{self.equivalent_al_mm/math.cos(math.radians(ANGLE_CAP_DEG)):.1f} mm cubre hasta {ANGLE_CAP_DEG:.0f}°).") from exc

    def audit(self) -> dict:
        return {"identifier": "TABLE-HARDENING-SPEKPY-EQ13", "table": self.table_path,
                "equivalent_al_mm_normal_incidence": self.equivalent_al_mm, "equivalent_al_source": self.equivalent_al_source,
                "angle_cap_deg": ANGLE_CAP_DEG,
                "axes": {n: {"minimum": float(v[0]), "maximum": float(v[-1]), "points": len(v)} for n, v in self.axes.items()},
                "generator_audit": self._audit}


def _floats(text):
    return [float(v) for v in text.split(",")]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    for flag, text in (("kvps", "kV"), ("cu", "Cu (mm)"), ("sides", "lados de campo (cm)"), ("base-al", "Al base total (mm)"),
                       ("extra-al", "Al extra de la mesa (mm); incluya 0")):
        parser.add_argument("--"+flag, required=True, help=f"{text}, lista separada por comas")
    parser.add_argument("--anode-angle", type=float, required=True)
    parser.add_argument("--dk", type=float, default=.5)
    args = parser.parse_args()
    try:
        table = generate_table(_floats(args.kvps), _floats(args.cu), _floats(args.sides), _floats(args.base_al),
                               _floats(args.extra_al), anode_angle_deg=args.anode_angle, dk_kev=args.dk)
        write_table(args.out, table)
        print(json.dumps({"table": str(args.out), "grid_sha256": table["audit"]["grid_sha256"], "measured": False}))
    except (InputError, ValueError, OSError) as exc:
        parser.exit(2, str(exc)+"\n")


if __name__ == "__main__":
    main()
