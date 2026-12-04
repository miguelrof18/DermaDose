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

    python -m skindose_verifier.table_attenuation PERFIL.json SALIDA.json
        [--espesor-carbono-mm T | --t0-referencia 0.8 --kvp-ref 70 --cu-ref 0.4]
        [--al-anadido-mm 1.0] [--densidad-g-cm3 1.78]
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from .domain import InputError

# NIST XCOM / Hubbell & Seltzer (1995), X-Ray Mass Attenuation Coefficients,
# NIST SRD 126, elemental tables Z = 6 (carbon, graphite) and Z = 13 (aluminium).
# Total mass attenuation coefficient mu/rho with coherent scattering, cm2/g.
NIST_ENERGY_KEV = np.array([10., 15., 20., 30., 40., 50., 60., 80., 100., 150., 200.])
NIST_MU_RHO = {
    "carbon": np.array([2.373, .8071, .4420, .2562, .2076, .1871, .1753, .1610, .1514, .1347, .1229]),
    "aluminium": np.array([26.23, 7.955, 3.441, 1.128, .5685, .3681, .2778, .2018, .1704, .1378, .1223]),
}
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


def equivalent_thickness_mm(target_transmission: float, hvl_mm_al: float,
                            density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3, material: str = "carbon") -> float:
    """Carbon thickness that gives ``target_transmission`` at normal incidence for this HVL."""
    if not 0 < target_transmission < 1:
        raise InputError("La transmisión de referencia debe estar entre 0 y 1.")
    mu = float(mass_attenuation(material, effective_energy_kev(hvl_mm_al)))*density_g_cm3
    return -math.log(target_transmission)/mu*10.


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

    def grid(self, total_al_mm: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(kvp, cu, hvl[kvp, cu]) on the largest grid covered at this total Al."""
        kvp = sorted({k for fam in self.families.values() for k in fam})
        cu = sorted({c for fam in self.families.values() for k in fam.values() for c in k[0]})
        ok_k = [k for k in kvp if all(self._safe(k, c, total_al_mm) for c in [0.])]
        ok_c = [c for c in cu if all(self._safe(k, c, total_al_mm) for k in ok_k)]
        if len(ok_k) < 2 or len(ok_c) < 2:
            raise InputError(f"No hay una rejilla de CHR con {total_al_mm} mm de Al total.")
        h = np.array([[self.at(k, c, total_al_mm) for c in ok_c] for k in ok_k])
        return np.array(ok_k), np.array(ok_c), h

    def _safe(self, kvp, cu, al) -> bool:
        try:
            self.at(kvp, cu, al)
            return True
        except InputError:
            return False


def table_total_factor(hvl: HVLTable, total_al_mm: float, thickness_mm: float,
                       density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3, angle_step_deg: float = 1.,
                       note: str = "") -> dict:
    """``table_total`` factor over (kvp, filtration_mm_cu, table_angle_deg) at one total Al."""
    kvp, cu, h = hvl.grid(total_al_mm)
    angles = np.arange(0., 90. + angle_step_deg/2, angle_step_deg)
    grid = transmission(h[:, :, None], thickness_mm, angles[None, None, :], density_g_cm3)
    return {
        "axes": {"kvp": kvp.tolist(), "filtration_mm_cu": cu.tolist(), "table_angle_deg": angles.tolist()},
        "grid": np.round(grid, 6).tolist(),
        "identifier": f"HVL-CARBON-{thickness_mm:.2f}MM",
        "provenance": (f"hvl_attenuation_model: T = exp(-mu/rho_C(E_eff(HVL1)) * {density_g_cm3} g/cm3 * "
                       f"{thickness_mm:.3f} mm / cos(theta)), theta held at {ANGLE_LIMIT_DEG:.0f} deg beyond it; "
                       f"E_eff from HVL1 in Al; HVL1 from {hvl.dataset} with {total_al_mm} mm Al total. "
                       f"{SOURCE}. Narrow-beam: no scatter build-up. {note}").strip(),
        "relative_standard_uncertainty": None,
    }


def profile_with_hvl_table(profile: dict, base_directory: Path, *, thickness_mm: float | None = None,
                           t0_reference: float | None = None, kvp_ref: float = 70., cu_ref: float = .4,
                           added_al_mm: float = 1., density_g_cm3: float = CARBON_FIBRE_DENSITY_G_CM3) -> dict:
    """Copy of ``profile`` with table_normal/table_angular replaced by the HVL ``table_total`` factor."""
    sf = profile.get("surface_factors") or {}
    if "dataset_directory" not in sf or "inherent_al_mm" not in sf:
        raise InputError("El perfil necesita surface_factors.dataset_directory e inherent_al_mm para la CHR.")
    directory = Path(sf["dataset_directory"])
    if not directory.is_absolute():
        directory = (Path(base_directory)/directory).resolve()
    hvl = HVLTable(directory)
    total_al = round(float(sf["inherent_al_mm"]) + added_al_mm, 6)
    if (thickness_mm is None) == (t0_reference is None):
        raise InputError("Indique el espesor de carbono o la transmisión de referencia, no ambos.")
    note = ""
    if thickness_mm is None:
        hvl_ref = hvl.at(kvp_ref, cu_ref, total_al)
        thickness_mm = equivalent_thickness_mm(t0_reference, hvl_ref, density_g_cm3)
        note = (f"Thickness chosen so that T = {t0_reference} at {kvp_ref} kV, {cu_ref} mm Cu "
                f"(HVL1 {hvl_ref:.2f} mm Al) at normal incidence.")
    out = json.loads(json.dumps(profile))
    factors = out["factors"]
    for key in ("table_normal", "table_angular"):
        factors.pop(key, None)
    factors["table_total"] = table_total_factor(hvl, total_al, thickness_mm, density_g_cm3, note=note)
    out["table_attenuation_model"] = {"model": "hvl_carbon_fibre", "thickness_mm": thickness_mm,
                                      "density_g_cm3": density_g_cm3, "added_al_mm_assumed": added_al_mm,
                                      "reference": note or "explicit thickness"}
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
    p.add_argument("--al-anadido-mm", type=float, default=1.)
    p.add_argument("--densidad-g-cm3", type=float, default=CARBON_FIBRE_DENSITY_G_CM3)
    a = p.parse_args(argv)
    profile = json.loads(a.perfil.read_text(encoding="utf8"))
    out = profile_with_hvl_table(profile, a.perfil.parent, thickness_mm=a.espesor_carbono_mm,
                                 t0_reference=a.t0_referencia, kvp_ref=a.kvp_ref, cu_ref=a.cu_ref,
                                 added_al_mm=a.al_anadido_mm, density_g_cm3=a.densidad_g_cm3)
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
