"""Lectura de contenido SR por (CodingSchemeDesignator, CodeValue), nunca por texto.

Los campos SR están anidados en ContentSequence (0040,A730). Los códigos DCM
siguen TID 10003/10003B/10003C y CID 10008, DICOM PS3.16. No se confunden
los valores por evento con los valores acumulados del estudio.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import math
from typing import Iterable

import pydicom
from pydicom.dataset import Dataset

from dermadose.domain import InputError, IrradiationEvent, RDSRData

XRAY_DOSE_SR_UID = "1.2.840.10008.5.1.4.1.1.88.67"
EVENT = "113706"
CODE = {
    "plane": "113764", "uid": "113769", "mode": "113721", "timestamp": "111526",
    "ka_r_gy": "113738", "kap_gy_m2": "122130", "kvp": "113733",
    "exposure_mas": "113736", "exposure_time": "113824", "current_ma": "113734",
    "filter_material": "113757",
    "primary_deg": "112011", "secondary_deg": "112012",
    "primary_end_deg": "113739", "secondary_end_deg": "113740",
    "table_x_iso": "128766", "table_y_iso": "128767", "table_z_iso": "128768",
    "table_long": "113751", "table_lat": "113752", "table_height": "113753",
    "sid_mm": "113750", "sod_mm": "113748", "srp_mm": "113737",
    "field_width_mm": "113789", "field_height_mm": "113788",
    "field_area_m2": "113790",
}
UNITS = {
    "ka_r_gy": {"Gy": 1., "dGy": 1e-1, "cGy": 1e-2, "mGy": 1e-3, "uGy": 1e-6},
    "kap_gy_m2": {"Gy.m2": 1., "Gym2": 1., "mGy.m2": 1e-3, "uGy.m2": 1e-6, "Gy.cm2": 1e-4,
                  "dGy.cm2": 1e-5, "cGy.cm2": 1e-6, "mGy.cm2": 1e-7, "uGy.cm2": 1e-10},
    "kvp": {"kV": 1.}, "exposure_mas": {"uA.s": 1e-3, "uAs": 1e-3, "mA.s": 1., "mAs": 1.},
    "exposure_time": {"ms": 1., "s": 1000.}, "current_ma": {"mA": 1.},
    "filter_thickness_mm": {"mm": 1.}, "field_area_m2": {"m2": 1., "cm2": 1e-4, "mm2": 1e-6},
    **{name: {"mm": 1., "cm": 10., "m": 1000.} for name in (
        "table_x_iso", "table_y_iso", "table_z_iso", "table_long", "table_lat",
        "table_height", "sid_mm", "sod_mm", "srp_mm", "field_width_mm", "field_height_mm")},
    **{name: {"deg": 1.} for name in (
        "primary_deg", "secondary_deg", "primary_end_deg", "secondary_end_deg")},
}


def concept(item: Dataset) -> tuple[str, str] | None:
    seq = getattr(item, "ConceptNameCodeSequence", None)
    if not seq:
        return None
    return str(seq[0].CodingSchemeDesignator), str(seq[0].CodeValue)


def descendants(item: Dataset):
    for child in getattr(item, "ContentSequence", []):
        yield child
        yield from descendants(child)


def nodes(item: Dataset, code: str) -> list[Dataset]:
    return [node for node in descendants(item) if concept(node) == ("DCM", code)]


def numeric(node: Dataset, field: str) -> tuple[float, str]:
    if getattr(node, "ValueType", None) != "NUM":
        raise InputError(f"{field}: se esperaba un valor NUM.")
    seq = getattr(node, "MeasuredValueSequence", None)
    if not seq or len(seq) != 1 or not getattr(seq[0], "MeasurementUnitsCodeSequence", None):
        raise InputError(f"{field}: NUM sin valor o unidad explícitos.")
    measured = seq[0]
    unit_code = measured.MeasurementUnitsCodeSequence[0]
    if str(unit_code.CodingSchemeDesignator) != "UCUM":
        raise InputError(f"{field}: unidad no UCUM.")
    unit = str(unit_code.CodeValue)
    if unit not in UNITS[field]:
        raise InputError(f"{field}: unidad desconocida {unit!r}.")
    value = float(measured.NumericValue) * UNITS[field][unit]
    if not math.isfinite(value):
        raise InputError(f"{field}: número no finito.")
    return value, unit


def scalar(item: Dataset, field: str) -> tuple[float | None, list[dict]]:
    readings = []
    for node in nodes(item, CODE[field]):
        value, unit = numeric(node, field)
        readings.append({"value": value, "source_value": str(node.MeasuredValueSequence[0].NumericValue),
                         "unit": unit, "concept": CODE[field]})
    if not readings:
        return None, []
    vals = [entry["value"] for entry in readings]
    if not all(math.isclose(vals[0], v, rel_tol=1e-8, abs_tol=1e-12) for v in vals[1:]):
        raise InputError(f"{field}: medidas múltiples distintas; no se promedian silenciosamente.")
    return vals[0], readings


COPPER_FILTERS = {("SCT", "66925006"), ("SRT", "C-12700"), ("SRT", "C-127F9")}
ALUMINIUM_FILTERS = {("SCT", "12503006"), ("SRT", "C-12000"), ("SRT", "C-120F9")}

# Optional motion fields for a level, stationary tabletop. Preserve observations even
# when another registration mode does not use them.
TABLE_ANGLES = {"113754", "113755", "113756", "128763", "128764", "128765"}
TABLE_END_START = {"113759": "table_long", "113760": "table_lat", "113761": "table_height",
                   "128769": "table_x_iso", "128770": "table_y_iso", "128771": "table_z_iso"}


TABLE_ANGLE_NAMES = {"113754": "inclinación cabeza-pies", "113755": "giro horizontal", "113756": "inclinación lateral",
                     "128763": "inclinación cabeza-pies", "128764": "giro horizontal", "128765": "inclinación lateral"}


def table_angle_warnings(events) -> list[str]:
    """Avisos de mesa inclinada o girada. No detienen el cálculo: se calcula como si
    el tablero estuviera nivelado y sin giro, y el aviso queda en los resultados."""
    worst, count = {}, 0
    for event in events:
        tilted = False
        for code, values in event.original.get("table_motion", {}).items():
            if code not in TABLE_ANGLES:
                continue
            for v in values:
                if v is not None and abs(v) > 1e-6:
                    tilted = True
                    name = TABLE_ANGLE_NAMES[code]
                    worst[name] = max(worst.get(name, 0.), abs(v))
        count += tilted
    if not count:
        return []
    detail = ", ".join(f"{name} hasta {value:.1f}°" for name, value in worst.items())
    return [f"Mesa inclinada o girada en {count} de {len(events)} eventos ({detail}). El cálculo supone el "
            "tablero nivelado y sin giro; la dosis y su localización en esos eventos son menos fiables."]


def check_level_stationary_table(event):
    """La mesa no debe moverse durante la exposición. La inclinación y el giro solo avisan
    (``table_angle_warnings``)."""
    for code, values in event.original.get("table_motion", {}).items():
        if code in TABLE_ANGLES:
            continue
        start = event.original.get(TABLE_END_START[code], [])
        expected = start[0]["value"] if start else None
        if expected is None or any(v is None or not math.isclose(v, expected, rel_tol=0., abs_tol=1e-6)
                                   for v in values):
            raise InputError(f"Evento {event.uid}: DCM {code} indica que la mesa se movió durante la exposición.")


def filter_stack(item: Dataset, uid: str) -> tuple[float | None, list[dict], str]:
    """Normalize each filter independently; never interpret Al thickness as Cu.

    The DICOM min/max codes describe the range of one filter. Unequal bounds do not determine a unique spectral thickness and are rejected.
    Distinct copper filters in the same stack contribute additively.
    """
    copper = []
    audit = []
    no_filter = False
    for container in nodes(item, "113771"):
        types = nodes(container, "113772")
        absent = any(getattr(n, "ConceptCodeSequence", None) and
                     (str(n.ConceptCodeSequence[0].CodingSchemeDesignator), str(n.ConceptCodeSequence[0].CodeValue))
                     == ("DCM", "111609") for n in types)
        materials = nodes(container, "113757")
        if absent:
            if materials or nodes(container, "113758") or nodes(container, "113773"):
                raise InputError(f"Evento {uid}: No filter contradice material/espesor declarado.")
            no_filter = True
            continue
        if len(materials) != 1 or not getattr(materials[0], "ConceptCodeSequence", None):
            raise InputError(f"Evento {uid}: material filtrante indeterminado.")
        code = materials[0].ConceptCodeSequence[0]
        material = (str(code.CodingSchemeDesignator), str(code.CodeValue))
        if material not in COPPER_FILTERS | ALUMINIUM_FILTERS:
            raise InputError(f"Evento {uid}: material de filtro {material} no caracterizado.")
        minimum = nodes(container, "113758")
        maximum = nodes(container, "113773")
        if len(minimum) > 1 or len(maximum) > 1:
            raise InputError(f"Evento {uid}: espesor de filtro ambiguo.")
        low = numeric(minimum[0], "filter_thickness_mm")[0] if minimum else None
        high = numeric(maximum[0], "filter_thickness_mm")[0] if maximum else None
        if low is None and high is None:
            raise InputError(f"Evento {uid}: filtro sin espesor.")
        if low is not None and high is not None and low > high:
            raise InputError(f"Evento {uid}: rango de espesor de filtro invertido.")
        if low is not None and high is not None and not math.isclose(low, high, rel_tol=1e-8, abs_tol=1e-8):
            raise InputError(f"Evento {uid}: intervalo de filtración no uniforme; no se sustituye por su media.")
        thickness = low if low is not None else high
        if thickness < 0:
            raise InputError(f"Evento {uid}: espesor de filtro negativo.")
        audit.append({"material_scheme": material[0], "material_code": material[1],
                      "minimum_mm": low, "maximum_mm": high, "selected_mm": thickness})
        if material in COPPER_FILTERS:
            copper.append(thickness)
    if no_filter and audit:
        raise InputError(f"Evento {uid}: No filter y filtros presentes en el mismo evento.")
    if no_filter:
        return 0.0, [], "explicit_no_filter"
    if not audit and nodes(item, "113758"):
        raise InputError(f"Evento {uid}: espesor de filtro sin identificación de material.")
    status = "copper_with_aluminium" if copper and len(copper) != len(audit) else (
        "copper" if copper else "no_copper_filter")
    return sum(copper) if copper else (0.0 if audit else None), audit, status if audit else "missing_filter_information"


def textual(item: Dataset, field: str) -> str | None:
    vals = nodes(item, CODE[field])
    if not vals:
        return None
    if len(vals) > 1:
        raise InputError(f"{field}: código duplicado.")
    node = vals[0]
    vt = str(node.ValueType)
    if vt == "CODE":
        seq = node.ConceptCodeSequence[0]
        return str(seq.CodeValue)
    if vt == "UIDREF":
        return str(node.UID)
    if vt == "DATETIME":
        return str(node.DateTime)
    if vt == "TEXT":
        return str(node.TextValue)
    raise InputError(f"{field}: tipo {vt} no reconocido.")


def intervention_patient_position(item: Dataset):
    """Read coded event posture and entrance, not free-text CodeMeaning."""
    def decode(code, modern, legacy):
        values = []
        for node in nodes(item, code):
            seq = getattr(node, "ConceptCodeSequence", [])
            if len(seq) != 1:
                return None
            scheme, value = str(seq[0].CodingSchemeDesignator), str(seq[0].CodeValue)
            values.append((modern if scheme == "SCT" else legacy if scheme in ("SRT", "SNM3") else {}).get(value))
        return values[0] if values and None not in values and len(set(values)) == 1 else None
    posture = decode("113744", {"40199007": "S", "1240000": "P", "102535000": "DR", "102536004": "DL"},
                     {"F-10340": "S", "F-10310": "P", "F-10317": "DR", "F-10319": "DL"})
    entrance = decode("113745", {"102540008": "HF", "102541007": "FF"},
                      {"F-10470": "HF", "F-10480": "FF"})
    recumbent = {("SCT", "102538003"), ("SRT", "F-10450"), ("SNM3", "F-10450")}
    for node in nodes(item, "113743"):
        seq = getattr(node, "ConceptCodeSequence", [])
        if len(seq) != 1 or (str(seq[0].CodingSchemeDesignator), str(seq[0].CodeValue)) not in recumbent:
            return None
    return entrance + posture if entrance and posture else None


REFERENCE_POINT_DEFINITION = "113780"


def reference_point_definitions(item: Dataset, exclude: set[int] = frozenset()) -> list[dict]:
    """Reference Point Definition (113780): CODE from DCID 10025, or free TEXT."""
    found = []
    for node in nodes(item, REFERENCE_POINT_DEFINITION):
        if id(node) in exclude:
            continue
        vt = str(getattr(node, "ValueType", ""))
        if vt == "CODE" and getattr(node, "ConceptCodeSequence", None):
            seq = node.ConceptCodeSequence[0]
            found.append({"value_type": "CODE", "scheme": str(seq.CodingSchemeDesignator),
                          "code": str(seq.CodeValue), "meaning": str(getattr(seq, "CodeMeaning", ""))})
        elif vt == "TEXT":
            found.append({"value_type": "TEXT", "text": str(getattr(node, "TextValue", ""))})
    unique = []
    for entry in found:
        if entry not in unique:
            unique.append(entry)
    return unique


def parse_event(item: Dataset) -> IrradiationEvent:
    orig: dict = {"intervention_patient_position": intervention_patient_position(item)}
    definitions = reference_point_definitions(item)
    if len(definitions) == 1:
        orig["reference_point_definition"] = {**definitions[0], "level": "event"}
    elif definitions:
        orig["reference_point_definition_conflict"] = definitions
    quality: dict[str, str] = {}
    values = {}
    for field in CODE:
        if field not in UNITS:
            continue
        value, readings = scalar(item, field)
        values[field] = value
        quality[field] = "present" if readings else "missing"
        if readings:
            orig[field] = readings
    uid = textual(item, "uid")
    if not uid:
        raise InputError("Irradiation Event UID (113769) ausente.")
    plane = textual(item, "plane")
    if not plane:
        raise InputError(f"Evento {uid}: Acquisition Plane (113764) ausente.")
    filtration, filter_audit, filter_status = filter_stack(item, uid)
    values["filtration_mm_cu"] = filtration
    quality["filtration_mm_cu"] = filter_status
    if filter_audit:
        orig["filter_stack"] = filter_audit
    # Philips exports detector dimensions under private coded concepts. They
    # describe the detector, not necessarily the collimated X-ray footprint.
    detector_containers = [n for n in descendants(item)
                           if concept(n) == ("99PHI-IXR-XPER", "023")]
    if len(detector_containers) == 1:
        sides = {}
        for node in descendants(detector_containers[0]):
            if concept(node) in {("99PHI-IXR-XPER", "024"), ("99PHI-IXR-XPER", "025")}:
                key = "x_mm" if concept(node)[1] == "024" else "y_mm"
                sides[key] = numeric(node, "field_width_mm")
        if set(sides) == {"x_mm", "y_mm"}:
            orig["detector_field_proxy_mm"] = {key: value[0] for key, value in sides.items()}
    shutter_codes = {"006": "bottom", "007": "left", "008": "right", "009": "top"}
    shutters = {}
    for node in descendants(item):
        name = concept(node)
        if name and name[0] == "99PHI-IXR-XPER" and name[1] in shutter_codes:
            side = shutter_codes[name[1]]
            if side in shutters:
                raise InputError(f"Evento {uid}: obturador Philips {side} duplicado.")
            shutters[side] = numeric(node, "field_width_mm")[0]
    if shutters:
        orig["philips_shutters_mm_at_1000_mm"] = shutters
    motion = {}
    for node in descendants(item):
        code = concept(node)
        if not code or code[0] != "DCM" or (code[1] not in TABLE_ANGLES and code[1] not in TABLE_END_START):
            continue
        field = "primary_deg" if code[1] in TABLE_ANGLES else TABLE_END_START[code[1]]
        try:
            value = numeric(node, field)[0]
        except (ValueError, TypeError, AttributeError):
            value = None
        motion.setdefault(code[1], []).append(value)
    if motion:
        orig["table_motion"] = motion
    table, system = None, None
    iso = tuple(values[k] for k in ("table_x_iso", "table_y_iso", "table_z_iso"))
    legacy = tuple(values[k] for k in ("table_lat", "table_long", "table_height"))
    if any(v is not None for v in iso) and not all(v is not None for v in iso):
        quality["table"] = "incomplete_isocenter_ignored"
    if all(v is not None for v in iso):
        table, system = iso, "isocenter"
    elif all(v is not None for v in legacy):
        table, system = legacy, "legacy"
    elif any(v is not None for v in legacy):
        quality["table"] = "incomplete_legacy_ignored"
    else:
        table, system = None, None
    # Enhanced RDSR (TID 10049): the Radiation Field Outline (130517) is a SCOORD3D
    # POLYGON or ELLIPSE. Traditional RDSR (TID 10003) has no collimation shape.
    field_shape = None
    outlines = [n for n in descendants(item) if concept(n) == ("DCM", "130517")]
    if outlines:
        kinds = {str(getattr(n, "GraphicType", "")).upper() for n in outlines}
        if kinds == {"ELLIPSE"}:
            field_shape = "circular"
        elif kinds == {"POLYGON"} and all(len(getattr(n, "GraphicData", [])) == 15 for n in outlines):
            field_shape = "rectangular"     # four corners plus the closing point (5 x 3 coordinates)
        quality["field_shape"] = f"from_rdsr_radiation_field_outline_{'_'.join(sorted(kinds)).lower()}"
        orig["radiation_field_outline_graphic_types"] = sorted(kinds)
    if values["field_width_mm"] is None and values["field_height_mm"] is None and values["field_area_m2"] is not None:
        if values["field_area_m2"] <= 0:
            raise InputError(f"Evento {uid}: área de colimación no positiva.")
        side_mm = math.sqrt(values["field_area_m2"]) * 1000.0
        values["field_width_mm"] = side_mm
        values["field_height_mm"] = side_mm
        quality["field_size"] = "square_equivalent_from_collimated_field_area"
        orig["collimated_field_area_m2"] = values["field_area_m2"]
    if values["exposure_mas"] is None and values["exposure_time"] is not None and values["current_ma"] is not None:
        # Exposure and average current need not multiply in pulsed operation: no substitution.
        quality["exposure_mas"] = "missing_not_inferred_from_current_time"
    elif values["exposure_mas"] is not None:
        quality["exposure_mas"] = "present"
    return IrradiationEvent(
        uid=uid, plane=plane, mode=textual(item, "mode"),
        ka_r_gy=values["ka_r_gy"], kap_gy_m2=values["kap_gy_m2"],
        kvp=values["kvp"], filtration_mm_cu=values["filtration_mm_cu"],
        exposure_mas=values["exposure_mas"], primary_deg=values["primary_deg"],
        secondary_deg=values["secondary_deg"], primary_end_deg=values["primary_end_deg"],
        secondary_end_deg=values["secondary_end_deg"], table_mm=table,
        table_system=system, sid_mm=values["sid_mm"], sod_mm=values["sod_mm"],
        srp_mm=values["srp_mm"], field_width_mm=values["field_width_mm"],
        field_height_mm=values["field_height_mm"], field_shape=field_shape, timestamp=textual(item, "timestamp"),
        quality=quality, original=orig, field_reference="detector")


def read_rdsr(path: str | Path) -> RDSRData:
    path = Path(path)
    dataset = pydicom.dcmread(path, stop_before_pixels=True)
    if str(getattr(dataset, "SOPClassUID", "")) != XRAY_DOSE_SR_UID:
        raise InputError("El fichero no tiene la SOP Class X-Ray Radiation Dose SR Storage.")
    event_nodes = [x for x in descendants(dataset) if concept(x) == ("DCM", EVENT)]
    if not event_nodes:
        raise InputError("RDSR sin contenedores Irradiation Event X-Ray Data (113706).")
    events = tuple(parse_event(x) for x in event_nodes)
    seen = [e.uid for e in events]
    if len(seen) != len(set(seen)):
        raise InputError("UID de evento repetido; no se duplicará su dosis.")
    # Accumulated X-Ray Dose (TID 10002) may declare the reference point once for
    # the study; an event-level definition always takes precedence.
    inside = {id(n) for event in event_nodes for n in descendants(event)}
    study_definitions = reference_point_definitions(dataset, inside)
    if len(study_definitions) == 1:
        events = tuple(ev if "reference_point_definition" in ev.original or
                       "reference_point_definition_conflict" in ev.original else
                       replace(ev, original={**ev.original, "reference_point_definition":
                                             {**study_definitions[0], "level": "accumulated"}})
                       for ev in events)
    totals = {}
    for k, codes, unit_field in (
        ("ka_r", ("113728", "113729"), "ka_r_gy"),
        ("kap", ("113726", "113727"), "kap_gy_m2"),
    ):
        vals = []
        for code in codes:
            for node in nodes(dataset, code):
                vals.append(numeric(node, unit_field)[0])
        totals[k] = sum(vals) if vals else None
    warnings = []
    for field, key in (("ka_r_gy", "ka_r"), ("kap_gy_m2", "kap")):
        total = totals[key]
        if total is not None:
            known = [getattr(ev, field) for ev in events]
            if all(x is not None for x in known) and not math.isclose(
                sum(known), total, abs_tol=1e-7, rel_tol=0.02
            ):
                warnings.append(f"Suma por evento de {field} difiere del total acumulado; revisar alcance/planos.")
    warnings += table_angle_warnings(events)
    return RDSRData(events, str(getattr(dataset, "Manufacturer", "")),
                    str(getattr(dataset, "ManufacturerModelName", "")),
                    sha256(path.read_bytes()).hexdigest(), totals["ka_r"], totals["kap"], tuple(warnings))


def _dicom_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        yield root
        return
    for path in root.rglob("*"):
        if path.is_file():
            yield path


def find_rdsr(root: str | Path) -> dict:
    """Locate X-Ray Radiation Dose SR files under a DICOM export directory.

    The scanner reads metadata only. It does not parse image pixels and does not
    export patient identifiers. XA/RF image objects are reported as non-candidates
    so a user can understand why a selected file cannot drive the calculator.
    """
    root = Path(root)
    if not root.exists():
        raise InputError(f"No existe la ruta: {root}")
    candidates = []
    rejected = Counter()
    unreadable = 0
    for path in _dicom_files(root):
        try:
            ds = pydicom.dcmread(path, stop_before_pixels=True, specific_tags=[
                "SOPClassUID", "Modality", "Manufacturer", "ManufacturerModelName",
                "StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID"
            ])
        except Exception:
            unreadable += 1
            continue
        sop = str(getattr(ds, "SOPClassUID", ""))
        modality = str(getattr(ds, "Modality", ""))
        if sop == XRAY_DOSE_SR_UID:
            try:
                parsed = read_rdsr(path)
                event_count = len(parsed.events)
                warnings = list(parsed.warnings)
                status = "readable_rdsr"
            except Exception as exc:
                event_count = None
                warnings = [str(exc)]
                status = "rdsr_but_not_readable_by_current_parser"
            candidates.append({
                "path": str(path),
                "status": status,
                "manufacturer": str(getattr(ds, "Manufacturer", "")),
                "model": str(getattr(ds, "ManufacturerModelName", "")),
                "event_count": event_count,
                "study_uid_sha256": sha256(str(getattr(ds, "StudyInstanceUID", "")).encode()).hexdigest()
                if getattr(ds, "StudyInstanceUID", None) else None,
                "series_uid_sha256": sha256(str(getattr(ds, "SeriesInstanceUID", "")).encode()).hexdigest()
                if getattr(ds, "SeriesInstanceUID", None) else None,
                "sop_instance_uid_sha256": sha256(str(getattr(ds, "SOPInstanceUID", "")).encode()).hexdigest()
                if getattr(ds, "SOPInstanceUID", None) else None,
                "warnings": warnings,
            })
        else:
            rejected[(modality or "unknown", sop or "unknown")] += 1
    return {
        "root": str(root),
        "rdsr_count": len(candidates),
        "rdsr_candidates": candidates,
        "non_rdsr_summary": [
            {"modality": modality, "sop_class_uid": sop, "count": count}
            for (modality, sop), count in sorted(rejected.items())
        ],
        "unreadable_file_count": unreadable,
        "privacy_note": "UIDs are hashed; patient name and patient ID are not exported.",
    }


def inventory(path: str | Path) -> dict:
    """Inventory of coded names and units only; no patient identifiers or free-text values."""
    ds = pydicom.dcmread(path, stop_before_pixels=True)
    counts = Counter()
    for node in descendants(ds):
        c = concept(node)
        if c:
            units = ""
            if getattr(node, "ValueType", "") == "NUM":
                seq = getattr(node, "MeasuredValueSequence", [])
                if seq and getattr(seq[0], "MeasurementUnitsCodeSequence", []):
                    units = str(seq[0].MeasurementUnitsCodeSequence[0].CodeValue)
            counts[(c[0], c[1], str(node.ValueType), units)] += 1
    return {"sop_class": str(getattr(ds, "SOPClassUID", "")), "concepts": [
        {"scheme": a, "code": b, "value_type": c, "unit": d, "count": n}
        for (a, b, c, d), n in sorted(counts.items())]}






