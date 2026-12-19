"""Edad, sexo, peso y talla del paciente.

Se leen del RDSR (cabecera DICOM y plantilla TID 10030 «Patient Characteristics») y
de ``datos_informe.json`` del caso, que prevalece porque los RDSR anonimizados suelen
venir sin ellos. Cada valor guarda su origen. Se usan para elegir el maniquí
antropomórfico (``dermadose.geometria.maniquies``) y en el informe.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

SEXOS = {"m": "M", "male": "M", "varon": "M", "varón": "M", "hombre": "M", "masculino": "M", "h": "M",
         "f": "F", "female": "F", "mujer": "F", "femenino": "F",
         # Código numérico (ISO/IEC 5218, el de muchos sistemas de historia clínica): 1 hombre, 2 mujer.
         "1": "M", "2": "F"}
# Códigos de TID 10030 (y sus equivalentes antiguos) para cada magnitud.
EDAD = {("DCM", "121033")}
SEXO = {("DCM", "121032")}
PESO = {("LN", "29463-7"), ("SCT", "27113001"), ("SRT", "F-01860"), ("DCM", "121069")}
TALLA = {("LN", "8302-2"), ("SCT", "50373000"), ("SRT", "F-01600")}
UNIDADES_EDAD = {"a": 1., "y": 1., "mo": 1/12, "wk": 7/365.25, "d": 1/365.25}
UNIDADES_PESO = {"kg": 1., "g": 1e-3, "[lb_av]": 0.45359237}
UNIDADES_TALLA = {"cm": 1., "m": 100., "mm": .1, "[in_i]": 2.54}


def sexo(valor) -> str | None:
    """'M', 'F' o None a partir de un texto libre, un código DICOM o el código numérico 1 (hombre) / 2 (mujer)."""
    if valor in (None, ""):
        return None
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)                       # 1.0 / 2.0 de una hoja de cálculo
    texto = str(valor).strip().lower()
    if texto in ("1.0", "2.0"):
        texto = texto[0]
    return SEXOS.get(texto) or (SEXOS.get(texto[:1]) if len(texto) == 1 else None)


def edad_anios(valor) -> float | None:
    """Años a partir de un número o de una edad DICOM (``045Y``, ``006M``, ``003W``, ``010D``)."""
    if valor in (None, ""):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip().upper().replace("AÑOS", "").replace("ANOS", "").strip()
    escala = {"Y": 1., "M": 1/12, "W": 7/365.25, "D": 1/365.25}
    try:
        if texto and texto[-1] in escala:
            return float(texto[:-1]) * escala[texto[-1]]
        return float(texto.replace(",", "."))
    except ValueError:
        return None


def _numero(valor) -> float | None:
    if valor in (None, ""):
        return None
    try:
        x = float(str(valor).replace(",", "."))
    except ValueError:
        return None
    return x if math.isfinite(x) and x > 0 else None


def _sr(dataset) -> dict:
    from dermadose.entrada.rdsr import concept, descendants
    out = {}
    for node in descendants(dataset):
        code = concept(node)
        if code is None:
            continue
        if code in SEXO and getattr(node, "ConceptCodeSequence", None):
            c = node.ConceptCodeSequence[0]
            out.setdefault("sexo", sexo(getattr(c, "CodeValue", "")) or sexo(getattr(c, "CodeMeaning", "")))
            continue
        for clave, codigos, unidades in (("edad_anios", EDAD, UNIDADES_EDAD), ("peso_kg", PESO, UNIDADES_PESO),
                                         ("talla_cm", TALLA, UNIDADES_TALLA)):
            if code in codigos and getattr(node, "ValueType", None) == "NUM":
                try:
                    medida = node.MeasuredValueSequence[0]
                    unidad = str(medida.MeasurementUnitsCodeSequence[0].CodeValue)
                    if unidad in unidades:
                        out.setdefault(clave, float(medida.NumericValue) * unidades[unidad])
                except (AttributeError, IndexError, ValueError, TypeError):
                    pass
    return out


def datos_paciente(rdsr: str | Path | None = None, datos: dict | None = None) -> dict:
    """``{sexo, edad_anios, peso_kg, talla_cm, origen: {campo: fuente}}``; lo que falta queda en None."""
    datos = datos or {}
    rdsr_vals = {}
    if rdsr is not None and Path(rdsr).is_file():
        import pydicom
        ds = pydicom.dcmread(rdsr, stop_before_pixels=True)
        cabecera = {"sexo": sexo(getattr(ds, "PatientSex", None)),
                    "edad_anios": edad_anios(getattr(ds, "PatientAge", None)),
                    "peso_kg": _numero(getattr(ds, "PatientWeight", None)),
                    "talla_cm": None if _numero(getattr(ds, "PatientSize", None)) is None
                    else _numero(getattr(ds, "PatientSize", None)) * 100.}
        sr = _sr(ds)
        for clave in ("sexo", "edad_anios", "peso_kg", "talla_cm"):
            if sr.get(clave) is not None:
                rdsr_vals[clave] = (sr[clave], "RDSR (TID 10030)")
            elif cabecera[clave] is not None:
                rdsr_vals[clave] = (cabecera[clave], "RDSR (cabecera)")
    propios = {"sexo": sexo(datos.get("sexo")), "edad_anios": edad_anios(datos.get("edad")),
               "peso_kg": _numero(datos.get("peso")), "talla_cm": _numero(datos.get("talla"))}
    out, origen = {}, {}
    for clave in ("sexo", "edad_anios", "peso_kg", "talla_cm"):
        if propios[clave] is not None:
            out[clave], origen[clave] = propios[clave], "datos_informe.json"
        elif clave in rdsr_vals:
            out[clave], origen[clave] = rdsr_vals[clave]
        else:
            out[clave] = None
    out["origen"] = origen
    return out


def leer_datos_caso(carpeta: str | Path) -> dict:
    """``datos_informe.json`` de la carpeta del caso, o {} si no existe o no es válido."""
    ruta = Path(carpeta) / "datos_informe.json"
    if not ruta.is_file():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}
