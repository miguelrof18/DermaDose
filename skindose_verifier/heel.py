"""Calculated anode-heel profile from SpekPy off-axis spectra.

The engine already applies the inverse-square law with the true source-point
distance. The heel profile is therefore defined as what remains after removing
that geometry: the relative air kerma at the same distance, normalised to the
central ray,

    P(kvp, Cu, tan_ac, tan_t) = K(x, y, z) * (r/z)**2 / K(0, 0, z),
    r**2 = x**2 + y**2 + z**2,  x = z*tan_ac,  y = z*tan_t.

It depends only on the emission direction, so one table serves every distance.
It contains the anisotropy and self-filtration of the anode and the longer
path through planar filters off axis, as modelled by SpekPy (Bujila et al.
2020; Poludniowski et al. 2021). It is calculated, never fitted to dose
measurements, and it is not a measured field profile.

Assumption to verify once per SpekPy version: SpekPy off-axis fluence follows
1/r**2 (its documentation lists the change in r**2 and the anode self-filtration
as the off-axis effects). The `report` command prints the values to check.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from .domain import InputError

SCHEMA_VERSION = 1
AXES = ("kvp", "filtration_mm_cu", "tan_ac", "tan_t")
ORIENTATION_KEYS = {"table", "anode_cathode_axis", "cathode_sign", "orientation_source"}
LIMITATIONS = [
    "Relative kerma only: the hardening of the off-axis spectrum is not propagated to B, f or table transmission.",
    "Planar filters perpendicular to the central ray (SpekPy obli=True), as for real flat filters.",
    "Symmetric about the anode-cathode plane: P(tan_ac, tan_t) = P(tan_ac, -tan_t).",
    "Focal-spot extent, off-focal radiation and tube ageing are not modelled.",
    "Valid for the total aluminium and the anode angle recorded in the table; regenerate for another tube.",
]


def _grid_sha256(grid: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(grid, dtype="<f8").tobytes()).hexdigest()


def _increasing(values, name, *, contains_zero=False, non_negative=False):
    arr = np.asarray(values, dtype=float)
    if (arr.ndim != 1 or arr.size < 2 or not np.all(np.isfinite(arr)) or np.any(np.diff(arr) <= 0)):
        raise InputError(f"Eje {name}: se requieren al menos dos valores finitos y crecientes.")
    if non_negative and arr[0] < 0:
        raise InputError(f"Eje {name}: valores negativos no admitidos.")
    if contains_zero and not np.any(arr == 0.):
        raise InputError(f"Eje {name}: debe incluir 0 (la normalización es el eje central).")
    return arr


def profile_from_kerma(kerma_off_axis, kerma_axis, tan_ac, tan_t):
    """P = K(off axis) (r/z)^2 / K(axis); isolates what is not inverse-square geometry."""
    return (np.asarray(kerma_off_axis, dtype=float)/float(kerma_axis))*(1.+np.asarray(tan_ac)**2+np.asarray(tan_t)**2)


def generate_table(kvps, cu_mm, tan_ac, tan_t, *, total_al_mm, anode_angle_deg, dk_kev=1.,
                   physics="casim", reference_distance_cm=100., target="W"):
    """Compute the heel profile table with SpekPy. Slow for fine grids; run once per tube."""
    kvps = _increasing(kvps, "kvp")
    cu = _increasing(cu_mm, "filtration_mm_cu", non_negative=True)
    ac = _increasing(tan_ac, "tan_ac", contains_zero=True)
    tt = _increasing(tan_t, "tan_t", contains_zero=True, non_negative=True)
    if not (math.isfinite(total_al_mm) and total_al_mm >= 0 and 0 < anode_angle_deg < 90 and 0 < dk_kev <= 1.
            and reference_distance_cm > 0 and kvps[0] > 5 and kvps[-1] <= 150):
        raise InputError("Parámetros de generación fuera de rango.")
    if physics not in ("casim", "kqp"):
        raise InputError("physics debe ser 'casim' (por defecto) o 'kqp' (más lento, anisotropía completa).")
    try:
        import spekpy as sp
    except ImportError as exc:
        raise InputError("Instale SpekPy: python -m pip install spekpy==2.5.4") from exc
    z = float(reference_distance_cm)
    grid = np.empty((len(kvps), len(cu), len(ac), len(tt)))
    for i, kvp in enumerate(kvps):
        for j, thickness in enumerate(cu):
            s = sp.Spek(kvp=float(kvp), th=float(anode_angle_deg), dk=float(dk_kev), targ=target,
                        mu_data_source="nist", physics=physics, z=z, obli=True)
            if total_al_mm:
                s.filter("Al", float(total_al_mm))
            if thickness:
                s.filter("Cu", float(thickness))

            def kerma(x_cm, y_cm):
                e, phi = s.get_spectrum(x=float(x_cm), y=float(y_cm), z=z, edges=False, flu=True, diff=True)
                mu = s.muen_air_data.get_muen_over_rho_air(e)
                return float(np.sum(np.asarray(e)*np.asarray(phi)*np.asarray(mu)))
            axis = kerma(0., 0.)
            if not axis > 0:
                raise InputError("Kerma axial nulo en la generación del perfil.")
            for k, a in enumerate(ac):
                for m, t in enumerate(tt):
                    grid[i, j, k, m] = profile_from_kerma(kerma(a*z, t*z), axis, a, t)
    if not np.all(np.isfinite(grid)) or np.any(grid <= 0):
        raise InputError("Perfil de talón no finito o no positivo.")
    centre = grid[:, :, int(np.flatnonzero(ac == 0.)[0]), int(np.flatnonzero(tt == 0.)[0])]
    if not np.allclose(centre, 1., rtol=0., atol=1e-9):
        raise InputError("El perfil no vale 1 en el eje central.")
    return {
        "schema_version": SCHEMA_VERSION,
        "identifier": "HEEL-SPEKPY-OFFAXIS",
        "axes": {"kvp": kvps.tolist(), "filtration_mm_cu": cu.tolist(), "tan_ac": ac.tolist(), "tan_t": tt.tolist()},
        "grid": grid.tolist(),
        "audit": {
            "generator": "SpekPy", "version": getattr(sp, "__version__", None) or _spekpy_version(),
            "physics_model": physics, "target": target, "anode_angle_deg": float(anode_angle_deg),
            "total_al_mm": float(total_al_mm), "dk_kev": float(dk_kev), "reference_distance_cm": z,
            "filters_perpendicular_to_central_ray": True,
            "tan_ac_positive_towards": "cathode (SpekPy convention for x)",
            "definition": "P = K(x,y,z) (r/z)^2 / K(0,0,z); inverse-square geometry removed because the engine applies it",
            "assumes": "SpekPy off-axis fluence follows 1/r^2; verify with the `report` command",
            "grid_sha256": _grid_sha256(grid), "limitations": LIMITATIONS, "measured": False,
        },
    }


def _spekpy_version():
    try:
        from importlib.metadata import version
        return version("spekpy")
    except Exception:
        return None


def write_table(path, table):
    """Create a new file; an existing table is never overwritten."""
    path = Path(path)
    if path.exists():
        raise InputError("La tabla de talón ya existe; use otro nombre, no se sobrescribe.")
    path.write_text(json.dumps(table, indent=1, ensure_ascii=False)+"\n", encoding="utf-8")


class HeelModel:
    """Relative air-kerma profile P in detector axes, built from a table and a declared tube orientation."""

    def __init__(self, table: dict, *, axis: str, cathode_sign: int, orientation_source: str, table_path: str = ""):
        if table.get("schema_version") != SCHEMA_VERSION:
            raise InputError(f"Tabla de talón: versión de esquema no admitida ({table.get('schema_version')!r}).")
        axes = table.get("axes", {})
        if set(axes) != set(AXES):
            raise InputError(f"Tabla de talón: se requieren los ejes {AXES}.")
        self.axes = {name: _increasing(axes[name], name, contains_zero=name in ("tan_ac", "tan_t"),
                                       non_negative=name == "tan_t") for name in AXES}
        grid = np.asarray(table.get("grid"), dtype=float)
        if grid.shape != tuple(len(self.axes[name]) for name in AXES) or not np.all(np.isfinite(grid)) or np.any(grid <= 0):
            raise InputError("Tabla de talón: dimensiones o valores inválidos.")
        audit = table.get("audit", {})
        if audit.get("grid_sha256") != _grid_sha256(grid):
            raise InputError("Tabla de talón: la suma de comprobación no coincide; la tabla se ha modificado.")
        centre = grid[:, :, int(np.flatnonzero(self.axes["tan_ac"] == 0.)[0]), int(np.flatnonzero(self.axes["tan_t"] == 0.)[0])]
        if not np.allclose(centre, 1., rtol=0., atol=1e-6):
            raise InputError("Tabla de talón: el perfil no está normalizado a 1 en el eje central.")
        if axis not in ("field_x", "field_y") or cathode_sign not in (-1, 1) or not str(orientation_source).strip():
            raise InputError("Orientación del tubo inválida.")
        self.grid, self.axis, self.cathode_sign = grid, axis, int(cathode_sign)
        self.orientation_source, self.table_path, self._audit = str(orientation_source), table_path, audit
        self._interpolator = RegularGridInterpolator(tuple(self.axes[n] for n in AXES), grid, bounds_error=True)

    @classmethod
    def from_config(cls, block: dict, *, base_directory: Path = Path(".")) -> "HeelModel":
        if not isinstance(block, dict) or set(block) - ORIENTATION_KEYS - {"comment", "_comment"}:
            raise InputError(f"tube_heel: claves admitidas {sorted(ORIENTATION_KEYS)}.")
        missing = sorted(ORIENTATION_KEYS - set(block))
        if missing:
            raise InputError("tube_heel: falta " + ", ".join(missing) + ". La orientación del tubo no se supone: "
                             "debe declararse con su procedencia.")
        path = Path(block["table"])
        path = path if path.is_absolute() else Path(base_directory)/path
        if not path.is_file():
            raise InputError("tube_heel: la tabla de talón no existe junto a la configuración.")
        try:
            table = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise InputError(f"tube_heel: no se pudo leer la tabla: {exc}") from exc
        return cls(table, axis={"field_x": "field_x", "field_y": "field_y"}.get(block["anode_cathode_axis"], ""),
                   cathode_sign=block["cathode_sign"], orientation_source=block["orientation_source"],
                   table_path=str(path))

    def evaluate(self, *, kvp: float, filtration_mm_cu: float, tan_field_x, tan_field_y) -> np.ndarray:
        """P at each ray, with tan_field_* the tangents of the angles to the field axes (detector frame)."""
        tx, ty = np.asarray(tan_field_x, dtype=float), np.asarray(tan_field_y, dtype=float)
        along, across = (tx, ty) if self.axis == "field_x" else (ty, tx)
        tan_ac, tan_t = self.cathode_sign*along, np.abs(across)
        shape = np.broadcast(tan_ac, tan_t).shape
        points = np.stack([np.full(shape, float(kvp)), np.full(shape, float(filtration_mm_cu)),
                           np.broadcast_to(tan_ac, shape), np.broadcast_to(tan_t, shape)], axis=-1).reshape(-1, 4)
        if not np.all(np.isfinite(points)):
            raise InputError("Perfil de talón: argumento no finito.")
        try:
            return self._interpolator(points).reshape(shape)
        except ValueError as exc:
            raise InputError("Perfil de talón: fuera del rango calculado; no se extrapola. "
                             "Regenere la tabla con ejes más amplios.") from exc

    def audit(self) -> dict:
        return {"identifier": "HEEL-SPEKPY-OFFAXIS", "table": self.table_path, "anode_cathode_axis": self.axis,
                "cathode_sign": self.cathode_sign, "orientation_source": self.orientation_source,
                "axes": {n: {"minimum": float(v[0]), "maximum": float(v[-1]), "points": len(v)} for n, v in self.axes.items()},
                "generator_audit": self._audit}


def report(table: dict, *, kvp: float, cu_mm: float, tan: float = .15) -> dict:
    """Values to check by eye against the literature: ratio cathode/anode side and the central value."""
    model = HeelModel(table, axis="field_x", cathode_sign=1, orientation_source="report")
    row = lambda a, t: float(model.evaluate(kvp=kvp, filtration_mm_cu=cu_mm, tan_field_x=a, tan_field_y=t))
    return {"kvp": kvp, "filtration_mm_cu": cu_mm, "tan": tan, "P_axis": row(0., 0.),
            "P_cathode_side": row(tan, 0.), "P_anode_side": row(-tan, 0.),
            "ratio_cathode_over_anode": row(tan, 0.)/row(-tan, 0.), "P_across_axis": row(0., tan)}


def _floats(text):
    return [float(v) for v in text.split(",")]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="Calcular la tabla con SpekPy")
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--kvps", required=True, help="Lista separada por comas")
    build.add_argument("--cu", required=True, help="Espesores de Cu (mm), lista separada por comas")
    build.add_argument("--tan-ac", required=True, help="Tangentes en el eje ánodo-cátodo (incluya 0)")
    build.add_argument("--tan-t", required=True, help="Tangentes transversales >= 0 (incluya 0)")
    build.add_argument("--al", type=float, required=True, help="Aluminio total (mm)")
    build.add_argument("--anode-angle", type=float, required=True)
    build.add_argument("--physics", default="casim", choices=("casim", "kqp"))
    build.add_argument("--dk", type=float, default=1.)
    rep = sub.add_parser("report", help="Valores de control de una tabla ya generada")
    rep.add_argument("table", type=Path)
    rep.add_argument("--kvp", type=float, required=True)
    rep.add_argument("--cu", type=float, default=0.)
    rep.add_argument("--tan", type=float, default=.15)
    args = parser.parse_args()
    try:
        if args.command == "build":
            table = generate_table(_floats(args.kvps), _floats(args.cu), _floats(args.tan_ac), _floats(args.tan_t),
                                   total_al_mm=args.al, anode_angle_deg=args.anode_angle, dk_kev=args.dk, physics=args.physics)
            write_table(args.out, table)
            print(json.dumps({"table": str(args.out), "grid_sha256": table["audit"]["grid_sha256"], "measured": False}))
        else:
            print(json.dumps(report(json.loads(args.table.read_text(encoding="utf-8")), kvp=args.kvp, cu_mm=args.cu, tan=args.tan), indent=1))
    except (InputError, ValueError, OSError) as exc:
        parser.exit(2, str(exc)+"\n")


if __name__ == "__main__":
    main()
