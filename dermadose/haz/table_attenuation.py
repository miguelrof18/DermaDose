"""Table attenuation from the half-value layer (HVL), as described for Radimetrics.

Bayer's white paper (G.COM.RI.11.2016.0815, 2016) models the table as
A = exp(-mu(HVL) rho d): a mass attenuation coefficient looked up from the beam
HVL for carbon fibre (rho = 1780 kg/m3) times the path d of the ray through the
table (printed there without the minus sign). The lookup itself is not
published. Here it is reconstructed with narrow-beam NIST data: the effective
energy E_eff is the monoenergetic energy with the same first HVL in aluminium,
and mu/rho of graphite is taken at E_eff.

This module builds a ``table_total`` factor tabulated over (kvp,
filtration_mm_cu, table_angle_deg), so the engine needs no change: the HVL of
each (kVp, Cu) comes from the spectra of a derived surface-factor dataset with
the profile's fixed aluminium plus the event aluminium.

Usage (writes a profile copy whose table factor is the HVL model):

    python -m dermadose.haz.table_attenuation PERFIL.json SALIDA.json
        [--espesor-carbono-mm T | --t0-referencia 0.8 --kvp-ref 70 --cu-ref 0.4]
        [--al-con-cu-mm 1.0] [--densidad-g-cm3 1.78]

--al-con-cu-mm is the aluminium that the equipment adds together with each Cu
filter (Philips Azurion: 1.0 mm); beams without Cu use the profile's fixed Al.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from dermadose import DATA_DIR
from dermadose.domain import InputError

# NIST XCOM / Hubbell & Seltzer (1995), X-Ray Mass Attenuation Coefficients,
# NIST SRD 126, elemental tables Z = 6 (carbon, graphite) and Z = 13 (aluminium).
# Total mass attenuation coefficient mu/rho with coherent scattering, cm2/g.
NIST_ENERGY_KEV = np.array([10., 15., 20., 30., 40., 50., 60., 80., 100., 150., 200.])
NIST_MU_RHO = {
    "carbon": np.array([2.373, .8071, .4420, .2562, .2076, .1871, .1753, .1610, .1514, .1347, .1229]),
    "aluminium": np.array([26.23, 7.955, 3.441, 1.128, .5685, .3681, .2778, .2018, .1704, .1378, .1223]),
    "hydrogen": np.array([.3854, .3764, .3695, .3570, .3458, .3355, .3260, .3091, .2944, .2651, .2429]),
    "nitrogen": np.array([3.831, 1.222, .6179, .3066, .2288, .1980, .1817, .1639, .1529, .1353, .1233]),
    "oxygen": np.array([5.952, 1.836, .8651, .3779, .2585, .2132, .1907, .1678, .1551, .1361, .1237]),
}
# Mezclas por la regla de Bragg (fracciones en masa). Poliuretano: composición de la
# tabla de materiales de NIST (ESTAR/XCOM, «Polyurethane», C25H42N2O6 aproximado).
MIXTURES = {
    "polyurethane": {"hydrogen": .041000, "carbon": .637000, "nitrogen": .042000, "oxygen": .280000},
}
MATTRESS_DENSITY_G_CM3 = .05      # espuma de poliuretano sin comprimir; supuesta si el perfil no la da
DENSITY_ALUMINIUM_G_CM3 = 2.699
CARBON_FIBRE_DENSITY_G_CM3 = 1.78       # value given by Bayer for the table
ANGLE_LIMIT_DEG = 80.                    # path held at its 80 deg value, as in the slab model
SOURCE = ("NIST SRD 126 (Hubbell & Seltzer 1995), Z=6 graphite and Z=13 aluminium, total mu/rho; "
          "model after Bayer G.COM.RI.11.2016.0815 (2016)")


def mass_attenuation(material: str, energy_kev) -> np.ndarray:
    """mu/rho (cm2/g) by log-log interpolation of the NIST table (10-200 keV, no edges for C and Al there)."""
    energy = np.asarray(energy_kev, dtype=float)
    if np.any(energy < NIST_ENERGY_KEV[0]) or np.any(energy > NIST_ENERGY_KEV[-1]):
        raise InputError("Energía fuera de la tabla NIST incluida (10–200 keV).")
    if material in MIXTURES:
        return sum(w*mass_attenuation(m, energy) for m, w in MIXTURES[material].items())
    return np.exp(np.interp(np.log(energy), np.log(NIST_ENERGY_KEV), np.log(NIST_MU_RHO[material])))


def effective_energy_kev(hvl_mm_al) -> np.ndarray:
    """Monoenergetic energy whose first HVL in aluminium equals ``hvl_mm_al``."""
    hvl = np.asarray(hvl_mm_al, dtype=float)
    if np.any(~np.isfinite(hvl)) or np.any(hvl <= 0):
        raise InputError("CHR no positiva.")
    target = math.log(2.)/(DENSITY_ALUMINIUM_G_CM3*hvl/10.)          # required mu/rho of Al, cm2/g
    log_mu = np.log(NIST_MU_RHO["aluminium"])                         # decreasing with energy here
    if np.any(target > NIST_MU_RHO["aluminium"][0]) or np.any(target < NIST_MU_RHO["aluminium"][-1]):
        raise InputError("CHR fuera del intervalo cubierto por la tabla de aluminio.")
    return np.exp(np.interp(-np.log(target), -log_mu, np.log(NIST_ENERGY_KEV)))


def transmission(hvl_mm_al, thickness_mm: float, angle_deg=0., density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3,
                 material: str = "carbon") -> np.ndarray:
    """exp(-mu(HVL) rho t / cos(theta)), theta held at ANGLE_LIMIT_DEG beyond it."""
    theta = np.radians(np.minimum(np.abs(np.asarray(angle_deg, dtype=float)), ANGLE_LIMIT_DEG))
    mu = mass_attenuation(material, effective_energy_kev(hvl_mm_al))*density_g_cm3      # 1/cm
    return np.exp(-mu*(thickness_mm/10.)/np.cos(theta))


def mattress_transmission(hvl_mm_al, free_thickness_mm: float, density_free_g_cm3: float, angle_deg=0.,
                          material: str = "polyurethane") -> np.ndarray:
    """Colchoneta: misma ley que el tablero con su masa por unidad de área.

    Al tumbarse el paciente la espuma se comprime: el espesor baja y la densidad sube
    en la misma proporción, de modo que la masa por unidad de área (rho_libre * t_libre)
    no cambia y la atenuación tampoco. El espesor bajo carga solo cuenta para la
    posición de la piel, no aquí.
    """
    return transmission(hvl_mm_al, free_thickness_mm, angle_deg, density_free_g_cm3, material)


def equivalent_thickness_mm(target_transmission: float, hvl_mm_al: float,
                            density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3, material: str = "carbon") -> float:
    """Carbon thickness that gives ``target_transmission`` at normal incidence for this HVL."""
    if not 0 < target_transmission < 1:
        raise InputError("La transmisión de referencia debe estar entre 0 y 1.")
    mu = float(mass_attenuation(material, effective_energy_kev(hvl_mm_al)))*density_g_cm3
    return -math.log(target_transmission)/mu*10.


# --- Modelo de DeLorenzo et al. (Med Phys 2018;45:1425-32, doi:10.1002/mp.12803) -------------
# Transmisión de haz ancho de mesa y colchoneta (con la dispersión hacia delante), medida con
# el campo definido sobre la mesa. Parametrización de SkinDose2D (TableTransmision.m), que
# cita ese artículo: T = f_kVCu(kV, Cu) · f_área(A) · f_ángulo(alfa).
DELORENZO_SOURCE = ("DeLorenzo MC, Yang K, Li X, Liu B. Med Phys 2018;45(4):1425-32 (doi:10.1002/mp.12803), "
                    "en la parametrización de SkinDose2D (TableTransmision.m)")
DELORENZO_AREA_MAX_M2 = 0.058
# Eje de área (cm²) del factor tabulado: constante por encima de 580 cm², como el ajuste.
AREA_AXIS_CM2 = [0.01, 1.] + [float(a) for a in range(10, 590, 10)] + [600., 1e4, 1e7]


def delorenzo_kv_cu(kvp, cu_mm) -> np.ndarray:
    kvp, cu = np.asarray(kvp, dtype=float), np.asarray(cu_mm, dtype=float)
    return 1 + 0.1321*np.log(1.5892*kvp + 0.1321) + 5.043e-2*np.log(1.5892*cu + 5.043e-2)


def delorenzo_area(area_cm2) -> np.ndarray:
    a = np.minimum(np.asarray(area_cm2, dtype=float)/1e4, DELORENZO_AREA_MAX_M2)
    return -12.47*a**2 + 1.7081*a + 0.4890


def delorenzo_angle(angle_deg) -> np.ndarray:
    """Término angular. SkinDose2D lo devuelve igual a 1 desde 80°, lo que produce un salto
    de 0,71 a 1; aquí se mantiene su valor de 80° (igual que la ley de camino del tablero)."""
    a = np.minimum(np.abs(np.asarray(angle_deg, dtype=float)), ANGLE_LIMIT_DEG)
    return -4.90e-05*a**2 + 3.07e-04*a + 1.0


class HVLTable:
    """First HVL (mm Al) of a surface-factor dataset as a function of (kVp, Cu, total Al).

    Reads the SpekPy spectra of a derived dataset (metadata.json "spectra") or
    Table 3 of Benmakhlouf et al. (2011) (table3_clinical.csv). Within one
    aluminium family the HVL is interpolated linearly in Cu and kVp over the
    points the family has; between families, linearly in aluminium. No
    extrapolation.
    """

    def __init__(self, dataset_directory: Path):
        directory = Path(dataset_directory)
        rows = []
        meta_path = directory/"metadata.json"
        meta = json.loads(meta_path.read_text(encoding="utf8")) if meta_path.exists() else {}
        if meta.get("spectra"):
            rows = [(float(s["kvp"]), float(s["cu_mm"]), round(float(s["total_al_mm"]), 6), float(s["hvl1_mm_al"]))
                    for s in meta["spectra"]]
        elif (directory/"table3_clinical.csv").exists():
            import csv
            with open(directory/"table3_clinical.csv", encoding="utf8") as fh:
                rows = sorted({(float(r["kvp"]), float(r["added_cu_mm"]), round(float(r["inherent_al_mm"]), 4),
                                float(r["hvl1_mm_al"])) for r in csv.DictReader(fh)})
        if not rows:
            raise InputError(f"El conjunto {directory} no contiene CHR (spectra ni table3_clinical.csv).")
        self.families: dict[float, dict[float, tuple[np.ndarray, np.ndarray]]] = {}
        for kvp, cu, al, h in rows:
            self.families.setdefault(al, {}).setdefault(kvp, ([], []))
            self.families[al][kvp][0].append(cu); self.families[al][kvp][1].append(h)
        for fam in self.families.values():
            for kvp, (cu, h) in list(fam.items()):
                order = np.argsort(cu)
                fam[kvp] = (np.asarray(cu)[order], np.asarray(h)[order])
        self.dataset = str(meta.get("dataset_id", directory.name))

    def _family(self, al: float, kvp: float, cu: float) -> float | None:
        fam = self.families[al]
        kv = np.array(sorted(fam))
        if not kv[0] <= kvp <= kv[-1]:
            return None
        i = int(np.clip(np.searchsorted(kv, kvp), 1, len(kv) - 1))
        values = []
        for k in (kv[i - 1], kv[i]):
            c, h = fam[k]
            if not c[0] - 1e-9 <= cu <= c[-1] + 1e-9:
                return None
            values.append(float(np.interp(cu, c, h)))
        w = 0. if kv[i] == kv[i - 1] else (kvp - kv[i - 1])/(kv[i] - kv[i - 1])
        return (1 - w)*values[0] + w*values[1]

    def at(self, kvp: float, cu_mm: float, total_al_mm: float) -> float:
        covered = {al: v for al in self.families if (v := self._family(al, kvp, cu_mm)) is not None}
        if not covered:
            raise InputError(f"Sin CHR para {kvp} kV y {cu_mm} mm Cu; no se extrapola.")
        al = np.array(sorted(covered))
        if not al[0] - 1e-3 <= total_al_mm <= al[-1] + 1e-3:
            raise InputError(f"{total_al_mm} mm de Al fuera de las familias con CHR para {kvp} kV y {cu_mm} mm Cu "
                             f"({al.min()}–{al.max()}); no se extrapola.")
        return float(np.interp(total_al_mm, al, [covered[a] for a in al]))

    def grid(self, fixed_al_mm: float, al_with_cu_mm: float = 0.) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(kvp, cu, hvl[kvp, cu]) on the largest covered grid.

        Total Al = fixed_al_mm, plus al_with_cu_mm in the columns with Cu > 0.
        """
        al = lambda c: fixed_al_mm + (al_with_cu_mm if c > 0 else 0.)
        kvp = sorted({k for fam in self.families.values() for k in fam})
        cu = sorted({c for fam in self.families.values() for k in fam.values() for c in k[0]})
        ok_k = [k for k in kvp if self._safe(k, 0., al(0.))]
        ok_c = [c for c in cu if all(self._safe(k, c, al(c)) for k in ok_k)]
        if len(ok_k) < 2 or len(ok_c) < 2 or ok_c[0] != 0.:
            raise InputError(f"No hay una rejilla de CHR con {fixed_al_mm} mm de Al fijo.")
        h = np.array([[self.at(k, c, al(c)) for c in ok_c] for k in ok_k])
        return np.array(ok_k), np.array(ok_c), h

    def _safe(self, kvp, cu, al) -> bool:
        try:
            self.at(kvp, cu, al)
            return True
        except InputError:
            return False


def table_total_factor(hvl: HVLTable, fixed_al_mm: float, thickness_mm: float,
                       density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3, angle_step_deg: float = 1.,
                       note: str = "", al_with_cu_mm: float = 0., mattress: dict | None = None) -> dict:
    """``table_total`` factor over (kvp, filtration_mm_cu, table_angle_deg).

    ``mattress`` = {"free_thickness_mm", "density_g_cm3", "material"} añade la colchoneta.
    """
    kvp, cu, h = hvl.grid(fixed_al_mm, al_with_cu_mm)
    angles = np.arange(0., 90. + angle_step_deg/2, angle_step_deg)
    grid = transmission(h[:, :, None], thickness_mm, angles[None, None, :], density_g_cm3)
    if mattress:
        grid = grid*mattress_transmission(h[:, :, None], mattress["free_thickness_mm"], mattress["density_g_cm3"],
                                          angles[None, None, :], mattress.get("material", "polyurethane"))
        note = (f"{note} Colchoneta: {mattress['material']} de {mattress['free_thickness_mm']:g} mm sin comprimir "
                f"y {mattress['density_g_cm3']:g} g/cm3 (masa por área conservada al comprimirse).").strip()
    return {
        "axes": {"kvp": kvp.tolist(), "filtration_mm_cu": cu.tolist(), "table_angle_deg": angles.tolist()},
        "grid": np.round(grid, 6).tolist(),
        "identifier": f"HVL-CARBON-{thickness_mm:.2f}MM" + ("+COLCHONETA" if mattress else ""),
        "provenance": (f"hvl_attenuation_model: T = exp(-mu/rho_C(E_eff(HVL1)) * {density_g_cm3} g/cm3 * "
                       f"{thickness_mm:.3f} mm / cos(theta)), theta held at {ANGLE_LIMIT_DEG:.0f} deg beyond it; "
                       f"E_eff from HVL1 in Al; HVL1 from {hvl.dataset} with {fixed_al_mm} mm Al fixed "
                       f"+ {al_with_cu_mm} mm Al with each Cu filter. "
                       f"{SOURCE}. Narrow-beam: no scatter build-up. {note}").strip(),
        "relative_standard_uncertainty": None,
    }


def delorenzo_factor(hvl: HVLTable, fixed_al_mm: float, al_with_cu_mm: float = 0., angle_step_deg: float = 1.) -> dict:
    """``table_total`` de DeLorenzo sobre (kvp, filtration_mm_cu, table_angle_deg, field_area_cm2).

    Usa la rejilla de tensiones y cobre de las CHR solo para tener los mismos ejes que el
    resto de modelos; la transmisión no depende de la CHR.
    """
    kvp, cu, _ = hvl.grid(fixed_al_mm, al_with_cu_mm)
    angles = np.arange(0., 90. + angle_step_deg/2, angle_step_deg)
    area = np.asarray(AREA_AXIS_CM2)
    grid = (delorenzo_kv_cu(kvp[:, None, None, None], cu[None, :, None, None])
            * delorenzo_angle(angles)[None, None, :, None] * delorenzo_area(area)[None, None, None, :])
    return {"axes": {"kvp": kvp.tolist(), "filtration_mm_cu": cu.tolist(), "table_angle_deg": angles.tolist(),
                     "field_area_cm2": area.tolist()},
            "grid": np.round(grid, 6).tolist(), "identifier": "DELORENZO-2018",
            "provenance": f"delorenzo_2018: T = f_kVCu · f_area · f_angle; {DELORENZO_SOURCE}. Ajuste genérico de "
                          "haz ancho de mesas y colchonetas de otros equipos; área del campo en la piel, constante "
                          "por encima de 580 cm²; término angular mantenido desde 80°.",
            "relative_standard_uncertainty": 0.10}


PACKAGE_DATA = DATA_DIR


class MeasuredHVLTable:
    """CHR medidas del haz (beam.hvl_measured) como función de (kVp, Cu); mismo uso que ``HVLTable``.

    Para cada filtro de Cu medido se interpola linealmente en kVp y, entre filtros, linealmente en
    Cu. El Al total no interviene: ya está en la medida. En kVp se prolonga linealmente (con la
    pendiente de las dos tensiones extremas) hasta 20 kV por debajo y 10 kV por encima.
    Un margen explícito sigue siendo simétrico. No se prolonga en Cu.
    """
    MARGIN_KVP = 10.
    LOWER_MARGIN_KVP = 20.

    def __init__(self, rows, margin_kvp: float | None = None):
        self.margin_kvp = self.MARGIN_KVP if margin_kvp is None else float(margin_kvp)
        self.lower_margin_kvp = self.LOWER_MARGIN_KVP if margin_kvp is None else self.margin_kvp
        lines: dict[float, dict[float, float]] = {}
        for r in rows or []:
            try:
                kvp, cu, h = float(r["kvp"]), float(r.get("cu_mm", 0.) or 0.), float(r["hvl_mm_al"])
            except (KeyError, TypeError, ValueError) as exc:
                raise InputError("beam.hvl_measured: cada fila necesita kvp, cu_mm y hvl_mm_al.") from exc
            if not (kvp > 0 and cu >= 0 and h > 0):
                raise InputError("beam.hvl_measured: valores no válidos.")
            lines.setdefault(cu, {})[kvp] = h
        self.lines = {cu: (np.array(sorted(v)), np.array([v[k] for k in sorted(v)]))
                      for cu, v in sorted(lines.items()) if len(v) >= 2}
        if not self.lines:
            raise InputError("Se necesitan CHR medidas a dos tensiones al menos para un mismo filtro de Cu.")
        self.families = {}  # compatibilidad con HVLTable (familias de Al): no aplica
        self.dataset = "CHR medidas del perfil (beam.hvl_measured)"

    def _line(self, cu, kvp):
        kv, h = self.lines[cu]
        if not kv[0] - self.lower_margin_kvp - 1e-9 <= kvp <= kv[-1] + self.margin_kvp + 1e-9:
            return None
        if kvp < kv[0]:
            value = float(h[0] + (kvp - kv[0])*(h[1] - h[0])/(kv[1] - kv[0]))
            return value if kvp > 0 and np.isfinite(value) and value > 0 else None
        if kvp > kv[-1]:
            return float(h[-1] + (kvp - kv[-1])*(h[-1] - h[-2])/(kv[-1] - kv[-2]))
        return float(np.interp(kvp, kv, h))

    def extrapolated(self, kvp, cu_mm=0.) -> bool:
        """True si la CHR de (kVp, Cu) sale de prolongar fuera de las tensiones medidas."""
        kvs = [kv for kv, _ in self.lines.values()]
        return not all(kv[0] - 1e-9 <= float(kvp) <= kv[-1] + 1e-9 for kv in kvs)

    def at(self, kvp: float, cu_mm: float, total_al_mm: float | None = None) -> float:
        kvp, cu = float(kvp), float(cu_mm or 0.)
        cus = np.array(sorted(self.lines))
        exact = cus[np.isclose(cus, cu, atol=1e-9)]
        if exact.size:
            v = self._line(float(exact[0]), kvp)
            if v is None:
                raise InputError(f"Sin CHR válida para {kvp:g} kV y {cu:g} mm Cu. Márgenes máximos: "
                                 f"{self.lower_margin_kvp:g} kV por debajo y {self.margin_kvp:g} kV por encima.")
            return v
        lower, upper = cus[cus < cu], cus[cus > cu]
        if not lower.size or not upper.size:
            raise InputError(f"Sin CHR medida para {cu:g} mm Cu (fuera de los filtros medidos); no se extrapola.")
        c0, c1 = float(lower[-1]), float(upper[0])
        v0, v1 = self._line(c0, kvp), self._line(c1, kvp)
        if v0 is None or v1 is None:
            raise InputError(f"Sin CHR medida para {kvp:g} kV y {cu:g} mm Cu; no se extrapola.")
        w = (cu - c0)/(c1 - c0)
        return (1 - w)*v0 + w*v1

    def grid(self, fixed_al_mm: float = 0., al_with_cu_mm: float = 0.):
        kvp = sorted({float(k) for kv, _ in self.lines.values() for k in kv})
        minimum = kvp[0]
        kvp = sorted({kvp[0] - self.margin_kvp, *kvp, kvp[-1] + self.margin_kvp})
        ok_k = [k for k in kvp if self._safe(k, 0.)]
        ok_c = [c for c in sorted(self.lines) if all(self._safe(k, c) for k in ok_k)]
        if len(ok_k) < 2 or len(ok_c) < 2 or ok_c[0] != 0.:
            raise InputError("Las CHR medidas no forman una rejilla (sin Cu y con Cu, a dos tensiones al menos).")
        # Conservar los nodos a −10 y −15 kV y todas las columnas de Cu anteriores.
        for margin in (15., self.lower_margin_kvp):
            lower = minimum - margin
            if lower < ok_k[0] and all(self._safe(lower, c) for c in ok_c):
                ok_k.insert(0, lower)
        return np.array(ok_k), np.array(ok_c), np.array([[self.at(k, c) for c in ok_c] for k in ok_k])

    def _safe(self, kvp, cu) -> bool:
        try:
            self.at(kvp, cu)
            return True
        except InputError:
            return False


def hvl_table(surface_factors: dict, base_directory: Path):
    """CHR del modelo: las medidas si el proveedor las usa (Benmakhlouf por CHR); si no, las del conjunto de tablas."""
    from dermadose.haz.surface_factors import beam_specification
    sf = beam_specification(surface_factors)
    if sf.get("provider") == "benmakhlouf_2011_hvl":
        return MeasuredHVLTable(sf.get("hvl_measured"))
    return HVLTable(hvl_dataset_directory(sf, base_directory))


def hvl_dataset_directory(surface_factors: dict, base_directory: Path) -> Path:
    """Directory whose spectra (or Benmakhlouf Table 3) give the HVL of the profile's beams."""
    sf = surface_factors or {}
    if sf.get("inherent_al_mm") is None:
        raise InputError("La transmisión por CHR necesita surface_factors.inherent_al_mm.")
    if sf.get("dataset_directory"):
        directory = Path(sf["dataset_directory"])
        return directory if directory.is_absolute() else (Path(base_directory)/directory).resolve()
    if sf.get("provider") == "benmakhlouf_2011":
        return PACKAGE_DATA/"benmakhlouf_2011"
    raise InputError("La transmisión por CHR necesita surface_factors con un conjunto de CHR "
                     "(dataset_directory o provider benmakhlouf_2011).")


TABLE_ATTENUATION_KEYS = {"model", "value", "default_value", "reason", "t0_reference", "kvp_ref", "cu_ref", "thickness_mm", "al_with_cu_mm",
                          "density_g_cm3", "provenance", "identifier", "mattress"}
TABLE_MODELS = ("hvl_carbon_fibre", "delorenzo_2018", "manual")


def expand_table_attenuation(data: dict, base_directory: Path) -> None:
    """Expand ``table_attenuation``; with a ``default_value`` (default_factors del perfil), the points outside
    the tabulated range take it, and so does the whole table when the model cannot be built."""
    spec = data.get("table_attenuation")
    default = spec.get("default_value") if isinstance(spec, dict) else None
    try:
        _expand_table_attenuation(data, base_directory)
    except InputError as exc:
        if default is None:
            raise
        data["table_attenuation"] = {"model": "manual", "value": default, "reason": str(exc),
                                     "provenance": "factor por defecto del perfil"}
        data.setdefault("_profile", {}).setdefault("warnings", []).append(
            f"Transmisión de la mesa: se usa el factor por defecto en todos los eventos ({exc})")
        _expand_table_attenuation(data, base_directory)
        return
    if default is not None:
        data["factors"]["table_total"]["fallback_value"] = float(default)


def _expand_table_attenuation(data: dict, base_directory: Path) -> None:
    """Replace ``data["table_attenuation"]`` by the ``table_total`` factor it defines (in place).

    The specification is kept under ``_table_attenuation`` (with the thickness
    used), so a configuration that has been expanded once validates again
    unchanged, e.g. in the uncertainty draws.
    """
    spec = data.pop("table_attenuation", None)
    if spec is None:
        return
    if not isinstance(spec, dict) or spec.get("model") not in TABLE_MODELS:
        raise InputError(f"table_attenuation.model debe ser uno de {list(TABLE_MODELS)}.")
    unknown = set(spec) - TABLE_ATTENUATION_KEYS
    if unknown:
        raise InputError(f"table_attenuation: claves desconocidas {sorted(unknown)}.")
    factors = data.get("factors", {})
    clash = {"table_total", "table_normal", "table_angular"} & set(factors)
    if clash:
        raise InputError(f"table_attenuation excluye {sorted(clash)}: doble conteo de la mesa.")
    if not spec.get("provenance"):
        raise InputError("table_attenuation requiere procedencia.")
    if spec["model"] == "manual":
        factors["table_total"] = {"value": spec.get("value"), "provenance": spec["provenance"],
                                  "identifier": "DEFAULT-FACTOR-TABLE", "relative_standard_uncertainty": None}
        data["factors"] = factors
        data["_table_attenuation"] = dict(spec)
        return
    from dermadose.haz.surface_factors import beam_specification
    if spec["model"] == "delorenzo_2018":
        sf = beam_specification(data.get("surface_factors"))
        hvl = hvl_table(sf, base_directory)
        factor = delorenzo_factor(hvl, float(sf["inherent_al_mm"]), float(spec.get("al_with_cu_mm", 0.)))
        factor["provenance"] = f"{spec['provenance']} | {factor['provenance']}"
        factors["table_total"] = factor
        data["factors"] = factors
        data["_table_attenuation"] = dict(spec)
        return
    out = profile_with_hvl_table(data, base_directory, thickness_mm=spec.get("thickness_mm"),
                                 t0_reference=spec.get("t0_reference"), kvp_ref=float(spec.get("kvp_ref", 70.)),
                                 cu_ref=float(spec.get("cu_ref", .4)), al_with_cu_mm=float(spec.get("al_with_cu_mm", 0.)),
                                 density_g_cm3=float(spec.get("density_g_cm3", CARBON_FIBRE_DENSITY_G_CM3)),
                                 mattress=spec.get("mattress"))
    factor = out["factors"]["table_total"]
    factor["provenance"] = f"{spec['provenance']} | {factor['provenance']}"
    if spec.get("identifier"):
        factor["identifier"] = str(spec["identifier"])
    factors["table_total"] = factor
    data["factors"] = factors
    data["_table_attenuation"] = {**spec, **out["table_attenuation_model"]}


def profile_with_hvl_table(profile: dict, base_directory: Path, *, thickness_mm: float | None = None,
                           t0_reference: float | None = None, kvp_ref: float = 70., cu_ref: float = .4,
                           al_with_cu_mm: float = 0., density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3,
                           mattress: dict | None = None) -> dict:
    """Copy of ``profile`` with table_normal/table_angular replaced by the HVL ``table_total`` factor."""
    from dermadose.haz.surface_factors import beam_specification
    sf = beam_specification(profile.get("surface_factors"))
    hvl = hvl_table(sf, base_directory)
    fixed_al = float(sf["inherent_al_mm"])
    ref_al = fixed_al + (al_with_cu_mm if cu_ref > 0 else 0.)
    if (thickness_mm is None) == (t0_reference is None):
        raise InputError("Indique el espesor de carbono o la transmisión de referencia, no ambos.")
    if mattress and t0_reference is not None:
        raise InputError("La transmisión de referencia T0 ya incluye la colchoneta: declare la colchoneta solo "
                         "con el espesor de carbono (doble conteo).")
    if mattress:
        for key in ("free_thickness_mm", "density_g_cm3"):
            if not (isinstance(mattress.get(key), (int, float)) and 0 < float(mattress[key]) < (500 if key[0] == "f" else 2)):
                raise InputError(f"Colchoneta: {key} no válido.")
        mattress = {"material": "polyurethane", **mattress}
    note = ""
    if thickness_mm is None:
        hvl_ref = hvl.at(kvp_ref, cu_ref, ref_al)
        thickness_mm = equivalent_thickness_mm(t0_reference, hvl_ref, density_g_cm3)
        note = (f"Thickness chosen so that T = {t0_reference} at {kvp_ref} kV, {cu_ref} mm Cu "
                f"(HVL1 {hvl_ref:.2f} mm Al) at normal incidence.")
    out = json.loads(json.dumps(profile))
    factors = out["factors"]
    for key in ("table_normal", "table_angular"):
        factors.pop(key, None)
    factors["table_total"] = table_total_factor(hvl, fixed_al, thickness_mm, density_g_cm3, note=note,
                                                  al_with_cu_mm=al_with_cu_mm, mattress=mattress)
    out["table_attenuation_model"] = {"model": "hvl_carbon_fibre", "thickness_mm": thickness_mm,
                                      "density_g_cm3": density_g_cm3, "al_with_cu_mm": al_with_cu_mm,
                                      "reference": note or "explicit thickness", "mattress": mattress}
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Perfil con la atenuación de mesa basada en la CHR (modelo de Bayer).")
    p.add_argument("perfil", type=Path)
    p.add_argument("salida", type=Path)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--espesor-carbono-mm", type=float)
    g.add_argument("--t0-referencia", type=float)
    p.add_argument("--kvp-ref", type=float, default=70.)
    p.add_argument("--cu-ref", type=float, default=.4)
    p.add_argument("--al-con-cu-mm", type=float, default=0.,
                   help="Al que el equipo añade con cada filtro de Cu (Azurion: 1.0)")
    p.add_argument("--densidad-g-cm3", type=float, default=CARBON_FIBRE_DENSITY_G_CM3)
    a = p.parse_args(argv)
    profile = json.loads(a.perfil.read_text(encoding="utf8"))
    out = profile_with_hvl_table(profile, a.perfil.parent, thickness_mm=a.espesor_carbono_mm,
                                 t0_reference=a.t0_referencia, kvp_ref=a.kvp_ref, cu_ref=a.cu_ref,
                                 al_with_cu_mm=a.al_con_cu_mm, density_g_cm3=a.densidad_g_cm3)
    # Relative paths in the copy keep pointing at the same files.
    if a.salida.parent.resolve() != a.perfil.parent.resolve():
        sf = out.get("surface_factors", {})
        if "dataset_directory" in sf and not Path(sf["dataset_directory"]).is_absolute():
            sf["dataset_directory"] = str((a.perfil.parent/sf["dataset_directory"]).resolve())
    a.salida.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf8")
    m = out["table_attenuation_model"]
    print(f"Espesor equivalente de carbono: {m['thickness_mm']:.2f} mm ({m['reference']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
