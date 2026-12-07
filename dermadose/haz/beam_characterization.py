"""Beam quality of a room from what can be measured or read: anode angle and HVL.

The fixed aluminium of the tube is fitted so that SpekPy, with the declared anode
angle, reproduces the HVL measured without copper; each tube voltage weighs the
same however many readings it has. HVL measured with copper are not fitted: they
check the fit. With the fitted aluminium the B and f tables of the tube are
derived (Benmakhlouf Eq. 13, ``spectral.build_dataset``) and kept in a cache
folder, keyed by everything that changes them, so they are computed once.

Docs: docs/perfil_equipo.md, «Caracterizar el haz de una sala».
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from dermadose import DATA_DIR
from dermadose.haz import spectral
from dermadose.domain import InputError

HVL_WARNING = 0.05      # |model/measured - 1| above this: warning
HVL_STOP = 0.10         # above this: the fit is rejected (wrong filter or angle)
AL_BOUNDS_MM = (0.5, 12.0)
DK_KEV = 0.5
# Same grid as the shipped Azurion tables (derived_azurion_hvl).
GRID = {"kvps": [40., 46., 50., 60., 70., 80., 90., 100., 110., 120., 125.],
        "copper": [0., .1, .2, .3, .4, .6, .9],
        "fields": [5., 10., 20., 25., 35.]}
SCHEMA = 1
NO_SPEKPY = ("Hace falta SpekPy para caracterizar el haz (python -m pip install spekpy==2.5.4). "
             "Sin él: declare beam.fixed_filtration_mm_al y use dosimetry.surface_factors = \"benmakhlouf_2011\" "
             "(tabla 3 de Benmakhlouf et al.), o copie las tablas ya generadas en otro equipo y declárelas en "
             "beam.spectral_dataset.")


def spekpy_version() -> str | None:
    try:
        from importlib.metadata import version
        return version("spekpy")
    except Exception:
        return None


def cache_root() -> Path:
    """Folder of fitted filtrations and generated tables (DERMADOSE_CACHE overrides it)."""
    env = os.environ.get("DERMADOSE_CACHE")
    return Path(env) if env else Path.home()/".dermadose"/"tablas_espectrales"


def _digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _hvl(kvp, total_al, cu, angle) -> float:
    try:
        return float(spectral.generate_spectrum(kvp, total_al, cu, anode_angle_deg=angle, dk_kev=DK_KEV)[3]["hvl1_mm_al"])
    except InputError as exc:
        if "SpekPy" in str(exc):
            raise InputError(NO_SPEKPY) from exc
        raise


def _measurements(measured) -> list[dict]:
    rows = []
    for m in measured or []:
        try:
            kvp, cu, hvl = float(m["kvp"]), float(m.get("cu_mm", 0.)), float(m["hvl_mm_al"])
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError("beam.hvl_measured: cada medida necesita kvp, hvl_mm_al y, si lleva filtro, cu_mm.") from exc
        if not (math.isfinite(kvp) and math.isfinite(cu) and math.isfinite(hvl)) or kvp <= 0 or cu < 0 or hvl <= 0:
            raise InputError(f"beam.hvl_measured: medida inválida {m}.")
        rows.append(dict(kvp=kvp, cu_mm=cu, hvl_mm_al=hvl))
    return rows


def _fit(rows, al_with_cu_mm, hvl_fn, bounds, *, what_to_check: str) -> dict:
    """Aluminium that reproduces the HVL without copper; the HVL with copper check it.

    Objective: mean over tube voltages of (HVL_model/HVL_measured - 1)², with the
    readings of each voltage averaged first, so repeated voltages do not dominate.
    ``hvl_fn(kvp, total_al, cu)`` returns the model HVL, or None outside its domain.
    """
    from scipy.optimize import minimize_scalar
    free = defaultdict(list)
    for r in rows:
        if r["cu_mm"] == 0 and hvl_fn(r["kvp"], sum(bounds)/2, 0.) is not None:
            free[r["kvp"]].append(r["hvl_mm_al"])
    if len(free) < 2:
        raise InputError("Para ajustar el aluminio fijo hacen falta CHR sin Cu a dos tensiones distintas como mínimo "
                         "(mejor tres o cuatro: 60, 80, 100 y 120 kV).")
    groups = {kvp: sum(v)/len(v) for kvp, v in free.items()}

    def loss(al):
        return sum((hvl_fn(kvp, al, 0.)/hvl - 1)**2 for kvp, hvl in groups.items())/len(groups)

    opt = minimize_scalar(loss, bounds=bounds, method="bounded", options={"xatol": 1e-3})
    al = float(opt.x)
    if not opt.success or min(al - bounds[0], bounds[1] - al) < 0.01:
        raise InputError(f"No hay un aluminio fijo entre {bounds[0]:g} y {bounds[1]:g} mm que reproduzca las CHR sin Cu; "
                         f"revise {what_to_check}.")
    report, warnings, stops = [], [], []
    for r in rows:
        total = al + (float(al_with_cu_mm) if r["cu_mm"] > 0 else 0.)
        model = hvl_fn(r["kvp"], total, r["cu_mm"])
        role = ("ajuste" if r["kvp"] in groups else "fuera del ajuste") if r["cu_mm"] == 0 else "comprobacion"
        if model is None:
            report.append(dict(kvp=r["kvp"], cu_mm=r["cu_mm"], total_al_mm=round(total, 4), measured_mm_al=r["hvl_mm_al"],
                               model_mm_al=None, relative_difference=None, role=role + " (sin datos del modelo)"))
            continue
        diff = model/r["hvl_mm_al"] - 1
        report.append(dict(kvp=r["kvp"], cu_mm=r["cu_mm"], total_al_mm=round(total, 4), measured_mm_al=r["hvl_mm_al"],
                           model_mm_al=round(model, 4), relative_difference=round(diff, 4), role=role))
        text = (f"CHR a {r['kvp']:g} kV y {r['cu_mm']:g} mm Cu: medida {r['hvl_mm_al']:g} mm Al, modelo {model:.2f} mm Al "
                f"({100*diff:+.1f} %)")
        if abs(diff) > HVL_STOP:
            stops.append(text)
        elif abs(diff) > HVL_WARNING:
            warnings.append(text + f"; revise {what_to_check}.")
    if stops:
        raise InputError("La caracterización del haz no reproduce las CHR medidas (más del "
                         f"{100*HVL_STOP:g} %): " + "; ".join(stops) + f". Revise {what_to_check}.")
    if len(groups) < 3:
        warnings.append(f"Aluminio ajustado con CHR sin Cu a solo {len(groups)} tensiones; se recomiendan tres o cuatro.")
    if not any(r["cu_mm"] > 0 for r in rows):
        warnings.append("No hay CHR con filtro de Cu: el ajuste no se ha podido comprobar con ellas.")
    return {"fixed_filtration_mm_al": round(al, 4), "al_with_cu_filter_mm": float(al_with_cu_mm),
            "objective": "media por tensión de (CHR_modelo/CHR_medida - 1)^2, solo CHR sin Cu",
            "rms_fit_relative": round(math.sqrt(opt.fun), 5), "fit_voltages_kvp": sorted(groups),
            "hvl": report, "warnings": warnings}


def fit_fixed_filtration(measured, anode_angle_deg: float, al_with_cu_mm: float = 0.) -> dict:
    """Fixed aluminium from the HVL, with SpekPy spectra of the declared anode angle."""
    rows = _measurements(measured)
    angle = float(anode_angle_deg)
    if not 0 < angle < 90:
        raise InputError("beam.anode_angle_deg debe estar entre 0 y 90°.")
    fit = _fit(rows, al_with_cu_mm, lambda kvp, al, cu: _hvl(kvp, al, cu, angle), AL_BOUNDS_MM,
               what_to_check="el filtro declarado (al_with_cu_filter_mm, Cu del haz) y el ángulo del ánodo")
    return {**fit, "anode_angle_deg": angle, "spekpy_version": spekpy_version(),
            "generator": "SpekPy, blanco W, dk = 0.5 keV, datos NIST"}


def fit_with_benmakhlouf_table3(measured, al_with_cu_mm: float = 0.) -> dict:
    """Fixed aluminium from the HVL listed in table 3 of Benmakhlouf et al. (no SpekPy, no anode angle).

    The aluminium is interpolated between the table's families (2.5–5.1 mm) and
    is used with the table's own B and f; tube voltages outside 50–150 kV do not
    enter the fit.
    """
    from dermadose.haz.table_attenuation import HVLTable
    table = HVLTable(DATA_DIR/"benmakhlouf_2011")
    families = sorted(table.families)

    def hvl(kvp, al, cu):
        try:
            return table.at(kvp, cu, al)
        except InputError:
            return None
    fit = _fit(_measurements(measured), al_with_cu_mm, hvl, (families[0] + 1e-4, families[-1] - 1e-4),
               what_to_check="las medidas y el filtro declarado; si el tubo es muy distinto de los de la tabla, "
                             "declare beam.fixed_filtration_mm_al o use SpekPy con el ángulo del ánodo")
    with_filter = fit["fixed_filtration_mm_al"] + float(al_with_cu_mm)
    uncovered = [cu for cu in (0.1, 0.2, 0.3, 0.4, 0.6, 0.9) if hvl(80., with_filter, cu) is None]
    if uncovered:
        fit["warnings"].append(
            f"La tabla 3 de Benmakhlouf no cubre {with_filter:.2f} mm de Al con "
            + ", ".join(f"{c:g}" for c in uncovered) + " mm de Cu: si el equipo usa esos filtros, sus eventos "
            "se detendrán por estar fuera del dominio de la tabla (con SpekPy y el ángulo del ánodo no ocurre).")
    return {**fit, "anode_angle_deg": None, "spekpy_version": None,
            "generator": "CHR de la tabla 3 de Benmakhlouf et al. 2011 (espectros SpekCalc de tungsteno)"}


def fitted_filtration(measured, anode_angle_deg, al_with_cu_mm=0., *, cache: Path | None = None) -> dict:
    """``fit_fixed_filtration`` once per measurement set; later calls read the cache."""
    key = _digest({"schema": SCHEMA, "kind": "fit", "angle": float(anode_angle_deg), "with_cu": float(al_with_cu_mm),
                   "measured": sorted(tuple(sorted(r.items())) for r in _measurements(measured)),
                   "bounds": AL_BOUNDS_MM, "spekpy": spekpy_version()})
    path = Path(cache or cache_root())/"ajustes"/f"{key[:16]}.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("key") == key:
                return {**data["fit"], "cache": "reutilizado"}
        except (OSError, ValueError):
            pass
    fit = fit_fixed_filtration(measured, anode_angle_deg, al_with_cu_mm)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps({"key": key, "fit": fit}, indent=1, ensure_ascii=False) + "\n")
    return {**fit, "cache": "calculado"}


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def dataset_key(anode_angle_deg, fixed_al_mm, al_with_cu_mm=0.) -> tuple[str, list[float]]:
    families = sorted({round(float(fixed_al_mm), 4), round(float(fixed_al_mm) + float(al_with_cu_mm), 4)})
    from dermadose.haz.surface_factors import benmakhlouf_2011
    meta = benmakhlouf_2011().metadata
    mono = meta["files_sha256"][meta["tables"]["monoenergetic"]["file"]]
    key = _digest({"schema": SCHEMA, "kind": "dataset", "angle": float(anode_angle_deg), "al_families": families,
                   "grid": GRID, "dk_kev": DK_KEV, "spekpy": spekpy_version(), "benmakhlouf_table1_sha256": mono})
    return key, families


def _valid_dataset(directory: Path) -> bool:
    try:
        meta = json.loads((directory/"metadata.json").read_text(encoding="utf-8"))
        return all(hashlib.sha256((directory/name).read_bytes()).hexdigest() == sha
                   for name, sha in meta["files_sha256"].items())
    except (OSError, ValueError, KeyError):
        return False


def _families(directory: Path) -> list[float]:
    meta = json.loads((Path(directory)/"metadata.json").read_text(encoding="utf-8"))
    return sorted({round(float(s["total_al_mm"]), 4) for s in meta.get("spectra", [])})


def ensure_dataset(anode_angle_deg, fixed_al_mm, al_with_cu_mm=0., *, cache: Path | None = None,
                   characterization: dict | None = None) -> Path:
    """Tables of B and f for this tube: from the cache if present, otherwise built once."""
    key, families = dataset_key(anode_angle_deg, fixed_al_mm, al_with_cu_mm)
    root = Path(cache or cache_root())
    directory = root/f"tubo_{float(anode_angle_deg):g}grados_{float(fixed_al_mm):.3f}mmAl_{key[:10]}"
    if _valid_dataset(directory):
        return directory
    if spekpy_version() is None:
        # Tables built on another computer (copied cache): same angle and aluminium families.
        for candidate in sorted(root.glob(f"tubo_{float(anode_angle_deg):g}grados_{float(fixed_al_mm):.3f}mmAl_*")):
            if _valid_dataset(candidate) and _families(candidate) == families:
                return candidate
    if directory.exists():
        shutil.rmtree(directory)
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".construyendo_", dir=root))
    try:
        build = work/"tablas"
        try:
            meta = spectral.build_dataset(build, kvps=GRID["kvps"], al_families=families, copper=GRID["copper"],
                                          fields=GRID["fields"], anode_angle_deg=float(anode_angle_deg), dk_kev=DK_KEV)
        except InputError as exc:
            if "SpekPy" in str(exc):
                raise InputError(NO_SPEKPY) from exc
            raise
        meta.update(dataset_id="DERIVED-SPEKPY-BENMAKHLOUF-EQ13-ROOM", cache_key=key,
                    beam_characterization=characterization or {"fixed_filtration_mm_al": float(fixed_al_mm),
                                                               "origin": "declarado en el perfil"})
        (build/"metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            os.replace(build, directory)
        except OSError:
            if not _valid_dataset(directory):   # another run built it at the same time
                raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return directory


def csv_sha256(directory: Path) -> str | None:
    try:
        meta = json.loads((Path(directory)/"metadata.json").read_text(encoding="utf-8"))
        return meta["files_sha256"].get("derived_clinical.csv")
    except (OSError, ValueError, KeyError):
        return None
