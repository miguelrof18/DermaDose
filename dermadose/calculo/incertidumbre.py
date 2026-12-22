"""Incertidumbre de la PSD calculada, según lo que el perfil del equipo declara medido o supuesto.

El presupuesto sigue el de Gañán Mora et al. para SkinDose2D, con las sensibilidades del programa
calculadas para el Azurion de Hemodinámica 1 (artículo de DermaDose, apartado de incertidumbre):

* Calibración del Ka,r: normal 10 % si ``calibration.cf`` es supuesto; 3,6 % si se midió.
* Mesa y colchoneta: con la transmisión supuesta, tablero (uniforme ±6,0 %) y densidad de la colchoneta
  (±5,5 %); con ``t0`` medida, normal 3 %.
* Colchoneta bajo carga (±2,3 %) y posición en la mesa (±2,0 %).
* Anatomía: TC del paciente ±5 %; maniquí ICRP ±10 %.
* B (1 %; uniforme 0,85–1,11 si es el factor por defecto constante), f (2,5 %), efecto talón (triangular 0,88–1–1,05) y resolución de la malla (±0,5 %).
* Retrodispersión en los bordes (uniforme entre 0,952 y 1) solo si el núcleo está apagado.

Cada componente es un factor multiplicativo (PSD real / PSD calculada); se combinan por Monte Carlo
con semilla fija. Las sensibilidades de mesa, colchoneta y posición proceden del Azurion y se aplican
a otros equipos como aproximación. No incluye ángulos de más de 50°, filtros en cuña ni datos
ausentes del RDSR.
"""
from __future__ import annotations

import numpy as np

SEED = 20261209
SAMPLES = 200_000


def components(config: dict, surface: str) -> list[dict]:
    """Componentes del presupuesto para una configuración efectiva y una superficie ('tc' o 'maniqui')."""
    assumed = set((config.get("_profile") or {}).get("assumed_fields") or [])
    kernel = config.get("scatter_kernel")
    kernel_on = kernel is True or (isinstance(kernel, dict) and kernel.get("enabled", True))
    out = []
    add = lambda key, label, kind, param: out.append({"clave": key, "componente": label, "tipo": kind, "param": param})
    if "calibration.cf" in assumed:
        add("kar", "Calibración del Ka,r sin medir (CF nominal)", "N", 0.10)
    else:
        add("kar", "Calibración del Ka,r medida", "N", 0.036)
    if "table.transmission" in assumed:
        add("tablero", "Tablero: espesor de carbono supuesto (3 a 6 mm)", "Usym", 0.060)
        add("colchoneta", "Colchoneta: densidad supuesta (0,03 a 0,10 g/cm³)", "Usym", 0.055)
    else:
        add("t0", "Mesa y colchoneta con T0 medida", "N", 0.03)
    add("colch_carga", "Colchoneta bajo carga (29 a 49 mm)", "Usym", 0.023)
    add("posicion", "Posición en la mesa (±50 mm)", "Usym", 0.020)
    if surface == "tc":
        add("anatomia", "Anatomía: TC del paciente", "Usym", 0.05)
    else:
        add("anatomia", "Anatomía: maniquí ICRP", "Usym", 0.10)
    if "dosimetry.surface_factors" in assumed:
        # Un B único frente a los de la tabla 3 de Benmakhlouf (50–120 kV, 0–0,9 mm Cu, campos de 10 a 25 cm):
        # con B = 1,47, entre −15 % y +11 %.
        add("B", "Factor de retrodispersión B por defecto (constante)", "U", [0.85, 1.11])
    else:
        add("B", "Factor de retrodispersión B", "N", 0.01)
    add("f", "Factor de conversión f", "N", 0.025)
    if not kernel_on:
        add("bordes", "Retrodispersión en los bordes del campo (núcleo apagado)", "U", [0.952, 1.0])
    add("talon", "Efecto talón", "T", [0.88, 1.0, 1.05])
    add("malla", "Resolución de la malla", "Usym", 0.005)
    return out


def budget(config: dict, surface: str, psd_gy: float | None = None) -> dict:
    """Incertidumbre combinada (k = 1), media del factor e intervalo del 95 % de la PSD real."""
    rng = np.random.default_rng(SEED)
    parts = components(config, surface)
    product = np.ones(SAMPLES)
    for part in parts:
        kind, p = part["tipo"], part["param"]
        draw = (rng.normal(1., p, SAMPLES) if kind == "N" else rng.uniform(1 - p, 1 + p, SAMPLES) if kind == "Usym"
                else rng.uniform(p[0], p[1], SAMPLES) if kind == "U" else rng.triangular(p[0], p[1], p[2], SAMPLES))
        part["u_pct"] = round(float(100*draw.std()/draw.mean()), 2)
        product *= draw
    total = sum(p["u_pct"]**2 for p in parts)
    for part in parts:
        part["contribucion_pct"] = round(100*part["u_pct"]**2/total, 1)
    low, median, high = np.percentile(product, [2.5, 50, 97.5])
    result = {"u_pct": round(float(100*product.std()/product.mean()), 1), "factor_medio": round(float(product.mean()), 3),
              "factor_p2_5": round(float(low), 3), "factor_p50": round(float(median), 3), "factor_p97_5": round(float(high), 3),
              "superficie": surface, "componentes": parts,
              "calibracion_medida": "calibration.cf" not in set((config.get("_profile") or {}).get("assumed_fields") or []),
              "metodo": f"Monte Carlo, {SAMPLES} muestras, semilla {SEED}; presupuesto de Gañán Mora et al. con "
                        "sensibilidades del Azurion de Hemodinámica 1 (aproximación para otros equipos)."}
    if psd_gy is not None:
        result.update(psd_gy=float(psd_gy), psd_p2_5_gy=float(psd_gy*low), psd_p97_5_gy=float(psd_gy*high))
    return result


def surface_kind(selection: dict) -> str:
    return "tc" if (selection or {}).get("mesh_choice") == "patient_stl" else "maniqui"
