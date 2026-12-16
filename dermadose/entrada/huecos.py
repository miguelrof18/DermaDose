"""Completar datos ausentes o imposibles de los eventos del RDSR (perfiles de investigación).

Los RDSR reales traen huecos de muchas formas: SID = 0, distancias vacías, ángulos o posición de mesa sin
registrar, campo sin colimación, kVp o filtración ausentes, kerma vacío. En vez de un arreglo para cada
variante, cada dato que el cálculo necesita se completa con la misma regla, de más a menos fiable:

1. el valor que comparten el evento anterior y el posterior del mismo plano (si coinciden);
2. el del evento válido del mismo plano más próximo en el tiempo (con la misma proyección si la hay);
3. el del perfil del equipo, si lo define (distancia foco–isocentro y punto de referencia, que son
   constantes del arco; nunca la SID, porque el detector se mueve);
4. una relación física: punto de referencia a 150 mm del isocentro hacia el foco (IEC 60601-2-43) y
   Ka,r = KAP / área del campo en el punto de referencia;
5. el del evento válido más próximo de cualquier plano (solo distancias, kVp y filtración).

Cada valor completado queda en ``original['recuperaciones']`` (método, evento donante, separación en
segundos) y en ``quality``. Lo que no se puede completar sigue la regla de siempre: se omite si su kerma es
despreciable y, si no, el cálculo se detiene con el motivo.
"""
from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime

# Distancia del punto de referencia de entrada al paciente al isocentro (IEC 60601-2-43).
IRP_FROM_ISOCENTER_MM = 150.

NOMBRES = {
    "sid_mm": "SID", "sod_mm": "distancia foco–isocentro", "srp_mm": "distancia foco–punto de referencia",
    "primary_deg": "ángulo primario", "secondary_deg": "ángulo secundario", "table_mm": "posición de mesa",
    "field_width_mm": "anchura del campo", "field_height_mm": "altura del campo", "kvp": "kVp",
    "filtration_mm_cu": "filtración", "ka_r_gy": "kerma de referencia",
}


def _finite(value):
    return value is not None and isinstance(value, (int, float)) and math.isfinite(value)


def _positive(value):
    return _finite(value) and value > 0


def valido(event, campo) -> bool:
    value = getattr(event, campo)
    if campo == "table_mm":
        return value is not None and len(value) == 3 and all(_finite(v) for v in value)
    if campo in ("primary_deg", "secondary_deg"):
        return _finite(value)
    if campo in ("filtration_mm_cu", "ka_r_gy"):
        return _finite(value) and value >= 0
    if campo == "sid_mm":
        return _positive(value) and (not _positive(event.sod_mm) or value > event.sod_mm)
    return _positive(value)


def _momento(event):
    digits = "".join(ch for ch in str(event.timestamp or "") if ch.isdigit() or ch == ".")
    try:
        return datetime.strptime(digits.split(".")[0][:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None


def _separacion(a, ia, b, ib):
    """Segundos entre dos eventos; sin hora, número de eventos (muy penalizado frente a cualquier hora)."""
    ta, tb = _momento(a), _momento(b)
    return abs((ta - tb).total_seconds()) if ta and tb else abs(ia - ib) * 1e6


def _misma_proyeccion(a, b):
    return all(_finite(x) and _finite(y) and abs(x - y) <= 2
               for x, y in ((a.primary_deg, b.primary_deg), (a.secondary_deg, b.secondary_deg)))


def _donante(events, index, campo, mismo_plano=True, proyeccion=False):
    event = events[index]
    candidatos = [(j, e) for j, e in enumerate(events) if j != index and valido(e, campo)
                  and (not mismo_plano or e.plane == event.plane)
                  and (campo != "table_mm" or e.table_system == event.table_system)
                  and (not proyeccion or _misma_proyeccion(event, e))]
    if not candidatos:
        return None
    j, donor = min(candidatos, key=lambda item: (_separacion(event, index, item[1], item[0]), item[0] < index))
    return j, donor


def _vecinos_coinciden(events, index, campo):
    """Anterior y posterior del mismo plano con el mismo valor válido."""
    event = events[index]
    antes = next((e for e in reversed(events[:index]) if e.plane == event.plane), None)
    despues = next((e for e in events[index + 1:] if e.plane == event.plane), None)
    if not antes or not despues or not valido(antes, campo) or not valido(despues, campo):
        return None
    a, b = getattr(antes, campo), getattr(despues, campo)
    iguales = (all(abs(x - y) <= 0.1 for x, y in zip(a, b)) if campo == "table_mm" else abs(a - b) <= 0.1)
    if campo == "table_mm" and antes.table_system != event.table_system:
        return None
    return (a, [antes.uid, despues.uid]) if iguales else None


def _perfil(equipment, event, campo):
    geometry = equipment.geometry_for(event.plane) if hasattr(equipment, "geometry_for") else {}
    clave = {"sid_mm": "source_to_detector_mm", "sod_mm": "source_to_isocenter_mm",
             "srp_mm": "source_to_irp_mm"}.get(campo)
    value = geometry.get(clave) if clave else None
    return float(value) if _positive(value) else None


def _completar(events, index, campo, equipment):
    """(valor, registro) o None."""
    event = events[index]
    coinciden = _vecinos_coinciden(events, index, campo)
    if coinciden:
        return coinciden[0], {"metodo": "eventos_anterior_y_posterior_coinciden", "donantes": coinciden[1]}
    distancia = campo in ("sid_mm", "sod_mm", "srp_mm")
    for proyeccion in ((True, False) if campo in ("sid_mm", "field_width_mm", "field_height_mm") else (False,)):
        hallado = _donante(events, index, campo, mismo_plano=True, proyeccion=proyeccion)
        if hallado:
            j, donor = hallado
            return getattr(donor, campo), {
                "metodo": "evento_mas_proximo_misma_proyeccion" if proyeccion else "evento_mas_proximo_mismo_plano",
                "donantes": [donor.uid], "separacion_s": _segundos(event, index, donor, j)}
    # La SID no se toma del perfil: el detector se mueve y un valor nominal no describe el evento.
    if distancia and campo != "sid_mm" and (value := _perfil(equipment, event, campo)) is not None:
        return value, {"metodo": "perfil_del_equipo"}
    if campo == "srp_mm" and valido(event, "sod_mm") and event.sod_mm > IRP_FROM_ISOCENTER_MM:
        return event.sod_mm - IRP_FROM_ISOCENTER_MM, {"metodo": "isocentro_menos_150_mm_IEC_60601_2_43"}
    if distancia or campo in ("kvp", "filtration_mm_cu"):
        hallado = _donante(events, index, campo, mismo_plano=False)
        if hallado:
            j, donor = hallado
            return getattr(donor, campo), {"metodo": "evento_mas_proximo_otro_plano", "donantes": [donor.uid],
                                           "separacion_s": _segundos(event, index, donor, j)}
    return None


def _segundos(a, ia, b, ib):
    s = _separacion(a, ia, b, ib)
    return round(s, 1) if s < 1e6 else None


def _kerma_desde_kap(event):
    """Ka,r = KAP / área del campo en el punto de referencia (campo definido en el detector)."""
    if not (_positive(event.kap_gy_m2) and all(valido(event, c) for c in
                                               ("field_width_mm", "field_height_mm", "sid_mm", "srp_mm"))):
        return None
    reference = event.field_reference or "detector"
    distance = event.sid_mm if reference == "detector" else event.sod_mm
    if not _positive(distance):
        return None
    area_m2 = event.field_width_mm * event.field_height_mm * (event.srp_mm / distance) ** 2 * 1e-6
    if event.field_shape == "circular":
        area_m2 *= math.pi / 4
    return event.kap_gy_m2 / area_m2 if area_m2 > 0 else None


ORDEN = ("sod_mm", "sid_mm", "srp_mm", "primary_deg", "secondary_deg", "table_mm",
         "field_width_mm", "field_height_mm", "kvp", "filtration_mm_cu")


def rellenar(events, equipment, campo_desde_kap=True):
    """Completar los huecos de todos los eventos. Devuelve los eventos completados."""
    events = list(events)
    for index, event in enumerate(events):
        updates, registro = {}, {}
        for campo in ORDEN:
            actual = replace(event, **updates)
            if valido(actual, campo):
                continue
            if campo == "srp_mm" and getattr(actual, campo) is None and _perfil(equipment, actual, campo):
                continue        # normalize() lo toma del perfil
            if (campo in ("field_width_mm", "field_height_mm") and campo_desde_kap and _positive(actual.kap_gy_m2)
                    and _positive(actual.ka_r_gy) and actual.field_width_mm is None and actual.field_height_mm is None):
                continue        # normalize() estima el campo con KAP / Ka,r
            hallado = _completar(events, index, campo, equipment)
            if hallado is None:
                continue
            value, info = hallado
            updates[campo] = tuple(value) if campo == "table_mm" else value
            registro[campo] = {**info, "valor_original": getattr(event, campo), "valor": updates[campo]}
        actual = replace(event, **updates)
        if not valido(actual, "ka_r_gy") and (kerma := _kerma_desde_kap(actual)) is not None:
            updates["ka_r_gy"] = kerma
            registro["ka_r_gy"] = {"metodo": "kap_entre_area_en_punto_de_referencia", "valor_original": event.ka_r_gy,
                                   "valor": kerma}
        if registro:
            quality = dict(event.quality)
            for campo, info in registro.items():
                quality[campo] = "estimado_" + info["metodo"]
            original = {**event.original, "recuperaciones": {**event.original.get("recuperaciones", {}), **registro}}
            events[index] = replace(event, **updates, quality=quality, original=original)
    return tuple(events)


def resumen(events) -> dict:
    """{campo: número de eventos completados} para avisos e informe."""
    cuenta = {}
    for event in events:
        for campo in event.original.get("recuperaciones", {}):
            cuenta[campo] = cuenta.get(campo, 0) + 1
    return cuenta


def texto_resumen(cuenta: dict) -> str:
    if not cuenta:
        return ""
    partes = [f"{NOMBRES.get(c, c)} en {n} evento{'s' if n > 1 else ''}" for c, n in sorted(cuenta.items())]
    return ("Datos ausentes o imposibles en el RDSR completados con eventos próximos, el perfil del equipo o "
            "relaciones físicas: " + ", ".join(partes) + ".")
