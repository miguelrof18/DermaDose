"""Factores por defecto introducidos a mano (bloque ``default_factors`` del perfil).

Para una sala sin caracterizar, o como reserva de una caracterizada: cuatro valores constantes
(calibración, transmisión de tablero y colchoneta, retrodispersión y conversión aire–agua) que el
cálculo usa cuando falta el dato del perfil o cuando el factor no se puede calcular (por ejemplo, un
evento fuera del rango de las tablas). Con ``always`` sustituyen al dato del perfil en todos los
eventos. Cada uso queda en los avisos, en los supuestos y en cada evento de los resultados.
"""
from __future__ import annotations

import math

from dermadose.domain import InputError

NAMES = {"cf": "Factor de calibración", "table_transmission": "Transmisión de la mesa",
         "backscatter": "Factor de retrodispersión", "water_air": "Conversión aire–agua"}
# (mínimo, máximo) admitidos; el mínimo de la calibración y de la transmisión queda excluido.
LIMITS = {"cf": (0., 5.), "table_transmission": (0., 1.), "backscatter": (1., 2.), "water_air": (.9, 1.2)}

# Valores que propone el botón del editor. B y f: tabla 3 de Benmakhlouf et al. (2011) para un haz de
# 80 kV, 3,1 mm Al y 0,2 mm Cu con un campo de 15 cm de lado en la piel (test_default_factors lo comprueba).
SUGGESTED = {
    "cf": (1.0, "sin corrección, se acepta el Ka,r que indica el equipo"),
    "table_transmission": (0.8, "valor supuesto de la plantilla para tablero y colchoneta; no es una medida"),
    "backscatter": (1.47, "tabla 3 de Benmakhlouf et al. (2011): 80 kV, 3,1 mm Al, 0,2 mm Cu, campo de 15 cm"),
    "water_air": (1.03, "tabla 3 de Benmakhlouf et al. (2011): 80 kV, 3,1 mm Al, 0,2 mm Cu, campo de 15 cm"),
}


def number(value) -> str:
    return f"{float(value):.4g}".replace(".", ",")


def read(block: dict | None) -> dict:
    """{"always": bool, nombre: valor, ...} con solo los factores escritos."""
    block = block or {}
    always = block.get("always", False)
    if not isinstance(always, bool):
        raise InputError("Perfil: default_factors.always debe ser true o false.")
    out = {"always": always}
    for name, label in NAMES.items():
        raw = block.get(name)
        value = raw["value"] if isinstance(raw, dict) and "value" in raw else raw
        if value is None:
            continue
        low, high = LIMITS[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not (low <= value <= high) or value <= 0:
            limits = f"mayor que 0 y no superar {number(high)}" if low == 0 else f"estar entre {number(low)} y {number(high)}"
            raise InputError(f"Perfil: default_factors.{name} ({label.lower()}) debe {limits}.")
        out[name] = float(value)
    for name, other in (("backscatter", "water_air"), ("water_air", "backscatter")):
        if name in out and other not in out:
            raise InputError(f"Perfil: falta default_factors.{other}: la retrodispersión y la conversión aire–agua "
                             "se dan juntas, porque se obtienen de la misma tabla.")
    if always and len(out) == 1:
        raise InputError("Perfil: default_factors.always está activado, pero no hay ningún factor por defecto escrito.")
    return out


def summarize(reports: list[dict]) -> list[dict]:
    """Uso de los factores por defecto en todo el cálculo, a partir del informe de cada evento."""
    out = []
    for name, label in NAMES.items():
        used = [(i, r["default_factors"][name]) for i, r in enumerate(reports, 1) if name in (r.get("default_factors") or {})]
        if used:
            out.append({"factor": name, "label": label, "value": used[0][1]["value"],
                        "event_indices": [i for i, _ in used], "event_count": len(reports),
                        "reasons": sorted({u["reason"] for _, u in used})})
    return out


def text(summary: list[dict]) -> str | None:
    """Frase para los supuestos y el informe PDF."""
    if not summary:
        return None
    parts = []
    for item in summary:
        n, total = len(item["event_indices"]), item["event_count"]
        where = "todos los eventos" if n == total else f"{n} de {total} eventos"
        parts.append(f"{item['label'].lower()} {number(item['value'])} en {where}")
    return "Factores por defecto introducidos a mano en el perfil, no calculados para el haz: " + "; ".join(parts) + "."
