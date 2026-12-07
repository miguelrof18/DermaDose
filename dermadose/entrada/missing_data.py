"""Valores por defecto documentados cuando falta un dato del RDSR.

Dos sustituciones, las mismas que aplica Radimetrics (Bayer):

* Distancia fuente–punto de referencia (DCM 113737) ausente: se deduce de la
  definición del punto de referencia (DCM 113780, DCID 10025) que declara el
  propio RDSR, en el evento o en el bloque acumulado.
* Colimación ausente (113788, 113789 y 113790): el área en el punto de
  referencia es KAP/Ka,r (haz uniforme) y se lleva al plano en que el perfil
  define el campo con la ley del inverso del cuadrado.

Cada sustitución queda en la calidad del evento, en ``original`` y en las
hipótesis del resumen. Un valor presente pero inválido (cero, negativo) no se
sustituye: no falta, está mal.
"""
from __future__ import annotations

from dataclasses import replace
import math
import re

from dermadose.domain import InputError, IrradiationEvent

# DICOM PS3.16, CID 10025 "Radiation Dose Reference Point" (esquema DCM).
# Cada entrada: significado y distancia fuente–punto de referencia en mm a
# partir de (SOD, SID). None: la distancia depende de la anatomía o de la mesa.
REFERENCE_POINTS = {
    "113860": ("15cm from Isocenter toward Source", lambda sod, sid: sod - 150.),
    "113861": ("30cm in Front of Image Input Surface", lambda sod, sid: None if sid is None else sid - 300.),
    "113941": ("In Detector Plane", lambda sod, sid: sid),
    "113965": ("100cm from X-Ray Source", lambda sod, sid: 1000.),
    "113862": ("1cm above Tabletop", None),
    "113863": ("30cm above Tabletop", None),
    "113864": ("15cm from Table Centerline", None),
    "113865": ("4.2cm above Breast Support Surface", None),
    "113964": ("At Surface of Patient", None),
}
SRP_QUALITY = "from_reference_point_definition_113780"
FIELD_QUALITY = "estimated_from_kap_over_ka_r"


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


_BY_MEANING = {_key(meaning): code for code, (meaning, _) in REFERENCE_POINTS.items()}
# Free texts that vendors write in place of the code. Philips Azurion: "15cm below
# BeamIsocenter", with 113737 = 113748 - 150 mm in every event of the RDSRs checked.
_BY_MEANING.update({_key("15cm below BeamIsocenter"): "113860"})


def reference_point_code(definition: dict | None) -> str | None:
    """CID 10025 code of a definition, from its code or from TEXT equal to a code meaning."""
    if not definition:
        return None
    if definition.get("value_type") == "CODE":
        if definition.get("scheme") == "DCM" and definition.get("code") in REFERENCE_POINTS:
            return definition["code"]
        return _BY_MEANING.get(_key(definition.get("meaning", "")))
    return _BY_MEANING.get(_key(definition.get("text", "")))


def _valid(value) -> bool:
    return value is not None and math.isfinite(float(value)) and float(value) > 0


def srp_from_definition(ev: IrradiationEvent, geometry: dict) -> tuple[float, dict] | None:
    """Return (SRP in mm, audit) when 113737 is missing and 113780 gives it."""
    if ev.srp_mm is not None:
        return None
    definition = ev.original.get("reference_point_definition")
    code = reference_point_code(definition)
    if code is None:
        return None
    meaning, rule = REFERENCE_POINTS[code]
    audit = {"definition": definition, "code": code, "meaning": meaning}
    if rule is None:
        audit["status"] = "definition_not_convertible_to_distance"
        return None
    sources = {}
    distances = {}
    for name, field, key in (("sod", "sod_mm", "source_to_isocenter_mm"), ("sid", "sid_mm", "source_to_detector_mm")):
        value = getattr(ev, field)
        if _valid(value):
            distances[name], sources[name] = float(value), "rdsr"
        elif _valid(geometry.get(key)):
            distances[name], sources[name] = float(geometry[key]), "equipment_profile"
        else:
            distances[name], sources[name] = None, "missing"
    if distances["sod"] is None and code == "113860":
        return None
    srp = rule(distances["sod"], distances["sid"])
    if not _valid(srp):
        return None
    audit.update(status="applied", srp_mm=float(srp), distances_mm=distances, distance_sources=sources)
    return float(srp), audit


def fill_srp(events, equipment) -> tuple[IrradiationEvent, ...]:
    """Apply the reference-point definition before any other SRP recovery."""
    result = []
    for ev in events:
        found = srp_from_definition(ev, equipment.geometry_for(ev.plane))
        if found is None:
            result.append(ev)
            continue
        srp, audit = found
        result.append(replace(ev, srp_mm=srp, quality={**ev.quality, "srp_mm": SRP_QUALITY},
                              original={**ev.original, "srp_from_reference_point_definition": audit}))
    return tuple(result)


def field_from_kap(ev: IrradiationEvent, shape: str, reference_distance_mm: float,
                   srp_mm: float) -> tuple[float, dict] | None:
    """Side (square) or diameter (circle) at the field reference plane from KAP/Ka,r."""
    if ev.field_width_mm is not None or ev.field_height_mm is not None:
        return None
    if ev.original.get("collimated_field_area_m2") is not None:
        return None
    kap, ka_r = ev.kap_gy_m2, ev.ka_r_gy
    if kap is None or ka_r is None or not (math.isfinite(kap) and math.isfinite(ka_r)) or kap <= 0 or ka_r <= 0:
        return None
    if not (_valid(reference_distance_mm) and _valid(srp_mm)):
        return None
    area_irp_m2 = kap/ka_r
    area_ref_m2 = area_irp_m2*(reference_distance_mm/srp_mm)**2
    if shape == "circular":
        size_mm = math.sqrt(4.*area_ref_m2/math.pi)*1000.
    elif shape == "rectangular":
        size_mm = math.sqrt(area_ref_m2)*1000.
    else:
        raise InputError(f"Forma de colimación desconocida: {shape}.")
    audit = {"method": "kap_over_ka_r_uniform_beam", "kap_gy_m2": kap, "ka_r_gy": ka_r,
             "area_at_reference_point_m2": area_irp_m2, "reference_point_mm": srp_mm,
             "field_reference_distance_mm": reference_distance_mm, "area_at_field_reference_m2": area_ref_m2,
             "shape": shape, "size_mm": size_mm,
             "size_definition": "diámetro" if shape == "circular" else "lado del cuadrado equivalente"}
    return size_mm, audit


def assumptions(events) -> list[str]:
    """Plain-language hypotheses for the summary, one per substitution used."""
    out = []
    srp = [ev for ev in events if ev.quality.get("srp_mm") == SRP_QUALITY]
    if srp:
        meanings = sorted({ev.original["srp_from_reference_point_definition"]["meaning"] for ev in srp})
        out.append(f"Distancia fuente–punto de referencia (113737) ausente en {len(srp)} evento(s): "
                   f"tomada de la definición del punto de referencia del RDSR (113780: {', '.join(meanings)}).")
    profile = [ev for ev in events if ev.quality.get("srp_mm") == "defaulted_from_equipment_configuration"]
    if profile:
        out.append(f"Distancia fuente–punto de referencia ausente en {len(profile)} evento(s) sin definición "
                   "113780 utilizable: tomada del perfil del equipo.")
    field = [ev for ev in events if ev.quality.get("field_size") == FIELD_QUALITY]
    if field:
        out.append(f"Colimación ausente en {len(field)} evento(s): área del campo estimada como KAP/Ka,r "
                   "(haz uniforme), con la forma del perfil. El control KAP/área de esos eventos no es independiente.")
    return out
