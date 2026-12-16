"""Catálogo de maniquíes antropomórficos y elección según el paciente.

Cada maniquí es un STL (mm) con un JSON del mismo nombre, como
``data/xcat_wholebody_body.json``, que además de ``coordinate_system``,
``length_unit`` y ``posterior_shoulder_midline_mm`` (anclaje para colocarlo en el
tablero) lleva el bloque::

    "maniqui": {"nombre": "ICRP_AF", "sexo": "F", "edad_min": 18, "edad_max": 120,
                "peso_kg": 60, "talla_cm": 163}

Por defecto son los de referencia de la ICRP: adultos de la Publicación 145, hombre (AM) y
mujer (AF), y pediátricos de la Publicación 156, niño y niña de 0 (recién nacido), 1, 5, 10 y
15 años. Cada uno cubre un intervalo de edad [edad_min, edad_max), con los límites a medio
camino entre edades de referencia: 0–0,5 · 0,5–3 · 3–7,5 · 7,5–12,5 · 12,5–18 · 18 en adelante
(un niño de 9 u 11 años usa el de 10; uno de 13, el de 15). Sin sexo conocido se usa el
masculino. El XCAT sigue en ``dermadose/data`` pero no entra en el
catálogo (``"catalogo": false``): solo se usa con ``--mesh xcat``.

Se buscan en ``dermadose/data``, en las carpetas de ``--maniquies`` y en las de la
variable de entorno ``DERMADOSE_MANIQUIES`` (separadas por ``os.pathsep``), para usar
mallas con licencia propia (ICRP 145, etc.) sin copiarlas en el repositorio.

Regla de elección, en este orden:
1. Solo maniquíes con anclaje de hombros (sin él no se pueden colocar).
2. Con la edad del paciente dentro de su intervalo [edad_min, edad_max) (por defecto, adulto:
   18–120 años). Sin edad conocida solo entran los adultos, salvo que la talla (< 150 cm) o el
   peso (< 40 kg) indiquen un niño: entonces entran todos y decide el tamaño.
3. Del sexo del paciente, si se conoce; un maniquí sin sexo declarado vale para ambos
   pero cede ante uno del mismo sexo.
4. El más próximo en peso y talla: distancia con 10 kg y 10 cm como unidad.
Si un criterio deja la lista vacía se relaja y se avisa. Sin datos del paciente se
usa el hombre adulto de la ICRP.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

from dermadose import DATA_DIR

MANIQUI_POR_DEFECTO = "icrp145_am.stl"   # sin sexo conocido: hombre adulto de la ICRP
ESCALA_PESO_KG = 10.
ESCALA_TALLA_CM = 10.
# Sin edad conocida, solo se consideran maniquíes pediátricos si el tamaño lo indica.
TALLA_NINO_CM = 150.
PESO_NINO_KG = 40.


def catalogo(carpetas=()) -> list[dict]:
    """Maniquíes disponibles: ``{stl, nombre, sexo, edad_min, edad_max, peso_kg, talla_cm, anclaje}``."""
    dirs = [Path(DATA_DIR)] + [Path(c) for c in carpetas]
    dirs += [Path(c) for c in os.environ.get("DERMADOSE_MANIQUIES", "").split(os.pathsep) if c.strip()]
    vistos, out = set(), []
    for carpeta in dirs:
        if not carpeta.is_dir():
            continue
        for meta in sorted(carpeta.glob("*.json")):
            stl = meta.with_suffix(".stl")
            if not stl.is_file() or stl.resolve() in vistos:
                continue
            try:
                datos = json.loads(meta.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if not isinstance(datos, dict) or "posterior_shoulder_midline_mm" not in datos:
                continue
            m = datos.get("maniqui") or {}
            if m.get("catalogo") is False:      # XCAT: solo con --mesh xcat
                continue
            vistos.add(stl.resolve())
            out.append({"stl": str(stl.resolve()),
                        "nombre": m.get("nombre") or stl.stem,
                        "sexo": (str(m["sexo"]).upper()[:1] if m.get("sexo") else None),
                        "edad_min": float(m.get("edad_min", 18)), "edad_max": float(m.get("edad_max", 120)),
                        "peso_kg": m.get("peso_kg"), "talla_cm": m.get("talla_cm")})
    return out


def _texto_edad(edad: float) -> str:
    if edad < 1:
        return f"{edad * 12:.0f} meses"
    return f"{edad:.0f} años" if abs(edad - round(edad)) < 0.05 else f"{edad:.1f} años"


def elegir(paciente: dict, carpetas=()) -> dict:
    """Maniquí para ``paciente`` (salida de ``entrada.paciente.datos_paciente``).

    Devuelve ``{stl, nombre, criterios, avisos, candidatos}``.
    """
    lista = catalogo(carpetas)
    if not lista:
        raise ValueError("No hay ningún maniquí con anclaje de hombros en el catálogo.")
    avisos, criterios = [], []
    sexo, edad = paciente.get("sexo"), paciente.get("edad_anios")
    peso, talla = paciente.get("peso_kg"), paciente.get("talla_cm")
    if sexo is None:
        # Sin sexo conocido se usa el hombre adulto, con aviso.
        avisos.append("Sexo del paciente desconocido (ni en el RDSR ni en datos_informe.json): se usa el "
                      "maniquí masculino.")
        sexo = "M"
        if edad is None and peso is None and talla is None:
            defecto = next((m for m in lista if Path(m["stl"]).name == MANIQUI_POR_DEFECTO), lista[0])
            return {"stl": defecto["stl"], "nombre": defecto["nombre"], "criterios": ["sin datos del paciente"],
                    "avisos": avisos, "candidatos": [m["nombre"] for m in lista]}
    pool = lista
    if edad is not None:
        dentro = [m for m in pool if m["edad_min"] <= edad < m["edad_max"]]
        if dentro:
            pool = dentro
            criterios.append(f"edad {_texto_edad(edad)} dentro del intervalo")
        else:
            avisos.append(f"Ningún maniquí cubre la edad de {_texto_edad(edad)}; se elige el más próximo en tamaño.")
    else:
        nino = (talla is not None and talla < TALLA_NINO_CM) or (peso is not None and peso < PESO_NINO_KG)
        adultos = [m for m in pool if m["edad_min"] >= 18]
        if adultos and not nino:
            pool = adultos
            criterios.append("edad desconocida: maniquíes adultos")
        elif nino:
            criterios.append("edad desconocida, tamaño de niño: todos los maniquíes")
            avisos.append("Edad del paciente desconocida; por su talla o peso se elige entre todos los maniquíes, "
                          "también los pediátricos. Indique la edad en datos_informe.json para afinar la elección.")

    if sexo is not None:
        mismo = [m for m in pool if m["sexo"] == sexo]
        neutro = [m for m in pool if m["sexo"] is None]
        if mismo:
            pool = mismo
            criterios.append(f"sexo {sexo}")
        elif neutro:
            pool = neutro
            criterios.append("sexo no declarado en el maniquí")
            avisos.append(f"No hay maniquí de sexo {sexo}; se usa uno sin sexo declarado.")
        else:
            avisos.append(f"No hay maniquí de sexo {sexo}; se elige entre los del otro sexo.")
    def distancia(m):
        d, n = 0., 0
        if peso is not None and m["peso_kg"] is not None:
            d, n = d + ((peso - float(m["peso_kg"])) / ESCALA_PESO_KG) ** 2, n + 1
        if talla is not None and m["talla_cm"] is not None:
            d, n = d + ((talla - float(m["talla_cm"])) / ESCALA_TALLA_CM) ** 2, n + 1
        # Sin medidas comparables, al final, pero conservando el orden del catálogo.
        return (0 if n else 1, math.sqrt(d))

    elegido = min(pool, key=distancia)
    if peso is not None or talla is not None:
        if elegido["peso_kg"] is None and elegido["talla_cm"] is None:
            avisos.append(f"El maniquí {elegido['nombre']} no declara peso ni talla; no se ha podido comparar el tamaño.")
        else:
            criterios.append("el más próximo en peso y talla")
    return {"stl": elegido["stl"], "nombre": elegido["nombre"], "criterios": criterios, "avisos": avisos,
            "candidatos": [m["nombre"] for m in lista]}
