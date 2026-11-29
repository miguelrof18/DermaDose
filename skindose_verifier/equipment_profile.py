"""Equipment profile v2: one editable JSON that characterises a room, with the origin of every datum.

A v2 profile groups what a physicist knows about the equipment (identification, geometry, table, tube,
dosimetry) and records, for each characterisation quantity, its value, its status and its source:

    "table": {"transmission": {"normal": {"value": 0.80, "status": "measured",
                                          "source": "cámara de ionización, 80 kV, 5 puntos"}}}

The profile is translated to the internal format (v1) before the engine reads it, so the engine does not
change and v1 files keep working. The field table FIELDS below is the single source of truth: the
translation, the JSON Schema for editors and the `check` report are all generated from it.

    python -m skindose_verifier.equipment_profile check perfil.json
    python -m skindose_verifier.equipment_profile migrate config/azurion_benmakhlouf_spekpy.json --out perfil.json
    python -m skindose_verifier.equipment_profile schema --out equipment_profile.schema.json
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

from .domain import InputError

PROFILE_SCHEMA = "dermadose.equipment/2"
STATUSES = {
    "measured": "medido en este equipo",
    "manufacturer": "documentación del fabricante o del propio equipo",
    "literature": "publicado para otro equipo o tipo de equipo",
    "assumed": "hipótesis sin respaldo",
}
MIGRATED_SOURCE = "valor de un perfil en formato anterior sin procedencia registrada; revisar y completar"
SECTIONS = ("identification", "geometry", "table", "tube", "dosimetry")
REQUIRED_SECTIONS = ("identification", "geometry", "table", "dosimetry")
SLAB_ANGLES = tuple(float(a) for a in range(91))
SLAB_CAP_DEG = 80.


@dataclass(frozen=True)
class Field:
    path: str                 # v2 path, dotted
    target: tuple[str, ...]   # v1 path
    kind: str                 # plain | datum_number | datum_factor
    help: str                 # Spanish description (editor hover and docs)
    required: bool = False
    schema: dict | None = None  # JSON-schema fragment for the value
    unit: str = ""
    how: str = ""             # how to obtain / measure it (Spanish)


_POS = {"type": "number", "exclusiveMinimum": 0}
_FRACTION = {"type": "number", "exclusiveMinimum": 0, "maximum": 1}
_SIGN = {"enum": [-1, 1]}
_VEC3 = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
_MAT3 = {"type": "array", "items": _VEC3, "minItems": 3, "maxItems": 3}
_TEXT = {"type": "string"}

FIELDS: tuple[Field, ...] = (
    # --- identificación
    Field("identification.manufacturer", ("manufacturer",), "plain", "Fabricante del equipo.", True, _TEXT),
    Field("identification.model", ("model",), "plain", "Modelo del equipo.", True, _TEXT),
    Field("identification.profile_version", ("version",), "plain",
          "Identificador de revisión del perfil. Permite reproducir el cálculo; cámbielo al modificar datos.", True, _TEXT),
    Field("identification.validation_status", ("validation_status",), "plain",
          "Estado de caracterización o validación que declara este perfil (por ejemplo, research_not_validated).", True, _TEXT),
    Field("identification.description", ("description",), "plain", "Texto libre: sala, fecha, quién caracterizó el equipo.", False, _TEXT),
    # --- geometría
    Field("geometry.source_to_isocenter_mm", ("geometry", "source_to_isocenter_mm"), "datum_number",
          "Distancia foco–isocentro.", True, _POS, "mm",
          "Documentación del fabricante o medida con cinta en la sala. El RDSR informa la distancia por evento."),
    Field("geometry.source_to_detector_mm", ("geometry", "source_to_detector_mm"), "datum_number",
          "Distancia de referencia foco–detector.", True, _POS, "mm",
          "Documentación del fabricante. El RDSR informa la distancia real de cada evento."),
    Field("geometry.source_to_irp_mm", ("geometry", "source_to_irp_mm"), "datum_number",
          "Distancia foco–punto de referencia intervencionista (IRP).", True, _POS, "mm",
          "Documentación del equipo o RDSR. No suponga una distancia fija desde el isocentro: depende del fabricante."),
    Field("geometry.field_reference", ("geometry", "field_reference"), "plain",
          "Plano al que se refieren las dimensiones del campo colimado en el RDSR.", True, {"enum": ["detector", "isocenter"]}),
    Field("geometry.primary_sign", ("geometry", "primary_sign"), "plain", "Signo del ángulo primario respecto a la convención interna.", True, _SIGN),
    Field("geometry.secondary_sign", ("geometry", "secondary_sign"), "plain", "Signo del ángulo secundario respecto a la convención interna.", True, _SIGN),
    Field("geometry.rotation_order", ("geometry", "rotation_order"), "plain", "Orden de aplicación de los giros del arco.", True,
          {"enum": ["primary_then_secondary", "secondary_then_primary"]}),
    Field("geometry.table_coordinates", ("geometry", "table_coordinates"), "plain",
          "Sistema de las posiciones de mesa del RDSR: relativas al isocentro o convencionales del equipo.", True, {"enum": ["legacy", "isocenter"]}),
    Field("geometry.isocenter_mm", ("geometry", "isocenter_mm"), "plain", "Coordenadas internas del isocentro. Por defecto, el origen.", False, _VEC3, "mm"),
    # --- mesa
    Field("table.half_width_mm", ("geometry", "table_half_width_mm"), "plain",
          "Semianchura del tablero. Obligatoria salvo que table.calibration la aporte.", False, _POS, "mm", "Medir el tablero con cinta."),
    Field("table.half_length_mm", ("geometry", "table_half_length_mm"), "plain",
          "Semilongitud del tablero. Obligatoria salvo que table.calibration la aporte.", False, _POS, "mm", "Medir el tablero con cinta."),
    Field("table.plane_z_mm", ("geometry", "table_plane_z_mm"), "plain",
          "Altura del plano de la mesa en el modelo de referencia (solo sin registro TC).", False, {"type": "number"}, "mm"),
    Field("table.origin_mm", ("geometry", "table_origin_mm"), "plain", "Origen de referencia de la mesa (solo sin registro TC).", False, _VEC3, "mm"),
    Field("table.matrix", ("geometry", "table_matrix"), "plain",
          "Matriz ortonormal de los ejes de la mesa al sistema interno (solo sin registro TC).", False, _MAT3),
    Field("table.calibration", ("geometry", "table_calibration"), "plain",
          "Calibración geométrica de la mesa para el registro TC → tablero → isocentro: objeto o ruta a un JSON.", False,
          {"type": ["object", "string"]}, "",
          "Con movimientos de un solo eje registrados en el RDSR: python -m skindose_verifier.table_calibration."),
    Field("table.transmission.normal", ("factors", "table_normal"), "datum_factor",
          "Transmisión de mesa y colchoneta a incidencia normal (cociente de kerma con y sin mesa).", True, _FRACTION, "",
          "Kerma en aire con cámara de ionización a distancia fija, con y sin mesa ni colchoneta en el haz, a varias tensiones "
          "(por ejemplo 60–120 kV) y con la filtración clínica."),
    # --- tubo
    Field("tube.model", ("tube_characterization", "model"), "plain", "Modelo del tubo.", False, _TEXT),
    Field("tube.assembly", ("tube_characterization", "assembly"), "plain", "Conjunto tubo-carcasa.", False, _TEXT),
    Field("tube.anode_material", ("tube_characterization", "anode_material"), "plain", "Material del ánodo.", False, _TEXT),
    Field("tube.anode_angle_deg", ("tube_characterization", "anode_angle_deg"), "datum_number", "Ángulo del ánodo.", False,
          {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 90}, "°",
          "Hoja de datos del conjunto del tubo."),
    Field("tube.focal_spots_mm", ("tube_characterization", "focal_spots_mm"), "plain", "Tamaños nominales de foco.", False,
          {"type": "array", "items": _POS}, "mm"),
    Field("tube.assembly_max_kvp", ("tube_characterization", "assembly_max_kvp"), "plain", "Tensión máxima del conjunto.", False, _POS, "kV"),
    Field("tube.fixed_effective_al_mm", ("tube_characterization", "fixed_effective_al_mm"), "datum_number",
          "Aluminio equivalente efectivo de la filtración fija, sin filtración añadida.", False, _POS, "mm Al",
          "Ajustar el aluminio efectivo a HVL medidas en el equipo sin filtración añadida, a varias tensiones. "
          "No es la filtración mínima del catálogo."),
    Field("tube.filtration_basis", ("tube_characterization", "filtration_basis"), "plain", "Base de la filtración efectiva declarada.", False,
          {"enum": ["nominal_assembly_scenario", "nominal_assembly_plus_collimator_scenario", "measured_effective_model"]}),
    Field("tube.assembly_minimum_total_al_equivalent_mm", ("tube_characterization", "assembly_minimum_total_al_equivalent_mm"), "plain",
          "Mínimo de Al equivalente total del conjunto (catálogo, no medido).", False, _POS, "mm Al"),
    Field("tube.included_plate_al_mm", ("tube_characterization", "included_plate_al_mm"), "plain", "Placa de filtro incluida.", False, _POS, "mm Al"),
    Field("tube.inherent_al_equivalent_mm", ("tube_characterization", "inherent_al_equivalent_mm"), "plain", "Al equivalente inherente del tubo.", False, _POS, "mm Al"),
    Field("tube.collimator_label_al_equivalent_mm", ("tube_characterization", "collimator_label_al_equivalent_mm"), "plain",
          "Al equivalente indicado en la etiqueta del colimador.", False, _POS, "mm Al"),
    Field("tube.installation_verified", ("tube_characterization", "installation_verified"), "plain",
          "Si los datos del tubo se han verificado en la instalación.", False, {"type": "boolean"}),
    Field("tube.sources", ("tube_characterization", "sources"), "plain", "Documentos de los que proceden los datos del tubo.", False,
          {"type": "array", "items": _TEXT}),
    Field("tube.output.reference_distance_mm", ("tube_output", "reference_distance_mm"), "plain",
          "Distancia de referencia del rendimiento del tubo.", False, _POS, "mm"),
    Field("tube.output.yield_gy_per_mas", ("tube_output", "yield_gy_per_mas"), "datum_factor",
          "Rendimiento del tubo a la distancia de referencia (estimación alternativa del kerma).", False, _POS, "Gy/mAs",
          "Kerma en aire con cámara calibrada a la distancia de referencia, a varias tensiones, dividido entre los mAs."),
    Field("tube.heel", ("tube_heel",), "plain",
          "Efecto talón calculado: tabla, eje ánodo-cátodo, sentido del cátodo y su procedencia. La orientación no se supone.", False,
          {"type": "object"}, "", "Orientación del tubo: documentación del equipo. La tabla se genera con python -m skindose_verifier.heel."),
    Field("table.hardening", ("table_hardening",), "plain",
          "Endurecimiento del haz por la mesa: tabla, aluminio equivalente y su procedencia. El aluminio equivalente no se supone.", False,
          {"type": "object"}, "", "Aluminio equivalente de tablero y colchoneta: documentación de la mesa. "
          "La tabla se genera con python -m skindose_verifier.hardening."),
    # --- dosimetría
    Field("dosimetry.dose_medium", ("dose_medium",), "plain", "Medio de la dosis calculada.", True, {"enum": ["water", "skin"]}),
    Field("dosimetry.correction_factor", ("factors", "cf"), "datum_factor",
          "Factor de corrección del kerma registrado (kerma medido / kerma informado en el IRP).", True, _POS, "",
          "Cámara calibrada en el IRP frente al Ka,r que informa el equipo, a varias tensiones y filtraciones."),
    Field("dosimetry.bsf", ("factors", "bsf"), "datum_factor",
          "Factor de retrodispersión explícito (solo sin proveedor espectral surface_factors).", False, _POS),
    Field("dosimetry.f_skin", ("factors", "f_skin"), "datum_factor",
          "Conversión a piel explícita (solo sin proveedor espectral surface_factors).", False, _POS),
    Field("dosimetry.surface_factors", ("surface_factors",), "plain",
          "Proveedor espectral de B y f. Con las mismas claves que el formato interno; inherent_al_mm admite el objeto valor/estado/fuente.", False,
          {"type": "object"}, "", "Tablas derivadas del equipo: python -m skindose_verifier.spectral."),
    Field("dosimetry.rdsr_relative_standard_uncertainty", ("rdsr_relative_standard_uncertainty",), "datum_number",
          "Incertidumbre estándar relativa del dato dosimétrico del RDSR. Si se omite, queda sin declarar.", False,
          {"type": "number", "minimum": 0}, "",
          "Certificado de calibración del medidor de producto kerma-área o criterio de aceptación del equipo."),
)
BY_PATH = {f.path: f for f in FIELDS}
SPECIAL_PATHS = {"table.transmission.angular", "dosimetry.surface_factors.inherent_al_mm", "table.hardening.equivalent_al_mm"}
TOP_LEVEL = {"$schema", "profile_schema", "extra_v1", *SECTIONS}


# ------------------------------------------------------------------ helpers
def _get(data: dict, path: tuple[str, ...], default=None):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return default
        data = data[key]
    return data


def _set(data: dict, path: tuple[str, ...], value) -> None:
    for key in path[:-1]:
        data = data.setdefault(key, {})
    data[path[-1]] = value


def _has(data: dict, path: tuple[str, ...]) -> bool:
    sentinel = object()
    return _get(data, path, sentinel) is not sentinel


def _dotted(path: str) -> tuple[str, ...]:
    return tuple(path.split("."))


def _deep_merge(base: dict, extra: dict) -> dict:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = deepcopy(value)
    return base


def _residual(original: Any, built: Any) -> Any:
    """What of `original` is missing or different in `built` (dicts recursively, other values whole)."""
    if isinstance(original, dict) and isinstance(built, dict):
        out = {}
        for key, value in original.items():
            if key not in built:
                out[key] = deepcopy(value)
            else:
                part = _residual(value, built[key])
                if part is not None:
                    out[key] = part
        return out or None
    return None if original == built else deepcopy(original)


def _finite(value, name: str, *, positive=False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (positive and value <= 0):
        raise InputError(f"{name}: se requiere un número finito{' positivo' if positive else ''}.")
    return float(value)


# ------------------------------------------------------------------ datum
def _read_datum(raw: Any, name: str, *, schema: dict | None) -> dict:
    if not isinstance(raw, dict) or set(raw) - {"value", "status", "source", "relative_standard_uncertainty", "identifier", "_ayuda", "_comment"}:
        raise InputError(f"{name}: se requiere un objeto con value, status y source "
                         "(opcionales: relative_standard_uncertainty, identifier).")
    missing = [k for k in ("value", "status", "source") if k not in raw]
    if missing:
        raise InputError(f"{name}: falta {', '.join(missing)}.")
    if raw["status"] not in STATUSES:
        raise InputError(f"{name}: status debe ser uno de {', '.join(STATUSES)}.")
    if not isinstance(raw["source"], str) or not raw["source"].strip():
        raise InputError(f"{name}: source no puede estar vacío; indique de dónde procede el dato.")
    value = _finite(raw["value"], f"{name}.value")
    if schema is not None:
        if "exclusiveMinimum" in schema and not value > schema["exclusiveMinimum"]:
            raise InputError(f"{name}.value: debe ser mayor que {schema['exclusiveMinimum']}.")
        if "exclusiveMaximum" in schema and not value < schema["exclusiveMaximum"]:
            raise InputError(f"{name}.value: debe ser menor que {schema['exclusiveMaximum']}.")
        if "minimum" in schema and not value >= schema["minimum"]:
            raise InputError(f"{name}.value: debe ser al menos {schema['minimum']}.")
        if "maximum" in schema and not value <= schema["maximum"]:
            raise InputError(f"{name}.value: debe ser como máximo {schema['maximum']}.")
    u = raw.get("relative_standard_uncertainty")
    if u is not None:
        _finite(u, f"{name}.relative_standard_uncertainty")
        if u < 0:
            raise InputError(f"{name}.relative_standard_uncertainty: no puede ser negativa.")
    return {"value": value, "status": raw["status"], "source": raw["source"].strip(),
            "relative_standard_uncertainty": u, "identifier": raw.get("identifier")}


def _factor_dict(datum: dict, default_identifier: str) -> dict:
    return {"value": datum["value"], "provenance": datum["source"], "identifier": datum["identifier"] or default_identifier,
            "relative_standard_uncertainty": datum["relative_standard_uncertainty"]}


def slab_grid(t0: float) -> list[float]:
    """T(theta)/T0 = T0^(1/cos(theta) - 1), constant beyond 80 degrees; six decimals like the shipped tables."""
    return [round(t0**(1./math.cos(math.radians(min(a, SLAB_CAP_DEG)))-1.), 6) for a in SLAB_ANGLES]


# ------------------------------------------------------------------ compile v2 -> v1
def is_v2(data: Any) -> bool:
    return isinstance(data, dict) and "profile_schema" in data


def compile_profile(profile: dict) -> dict:
    """Translate a v2 profile to the internal format and attach the characterisation record."""
    if not is_v2(profile):
        raise InputError("No es un perfil v2: falta profile_schema.")
    if profile["profile_schema"] != PROFILE_SCHEMA:
        raise InputError(f"profile_schema {profile['profile_schema']!r} no admitido; se esperaba {PROFILE_SCHEMA!r}.")
    unknown = sorted(k for k in profile if k not in TOP_LEVEL and not str(k).startswith("_"))
    if unknown:
        raise InputError(f"Secciones desconocidas: {', '.join(unknown)}. Secciones admitidas: {', '.join(SECTIONS)}.")
    for section in REQUIRED_SECTIONS:
        if not isinstance(profile.get(section), dict):
            raise InputError(f"Falta la sección obligatoria '{section}'.")
    _check_unknown_keys(profile)
    out: dict[str, Any] = {}
    record: list[dict] = []
    for field in FIELDS:
        v2 = _dotted(field.path)
        if not _has(profile, v2):
            if field.required:
                raise InputError(f"Falta el campo obligatorio {field.path}.")
            continue
        raw = _get(profile, v2)
        if field.kind == "plain":
            if raw is None:
                continue
            _check_plain(raw, field)
            _set(out, field.target, deepcopy(raw))
            continue
        datum = _read_datum(raw, field.path, schema=field.schema)
        record.append(_record(field.path, datum, field))
        if field.kind == "datum_number":
            _set(out, field.target, datum["value"])
        else:
            _set(out, field.target, _factor_dict(datum, field.target[-1].upper()))
    if "table_calibration" not in out.get("geometry", {}):
        for key, path in (("table_half_width_mm", "table.half_width_mm"), ("table_half_length_mm", "table.half_length_mm")):
            if key not in out["geometry"]:
                raise InputError(f"Falta {path}: sin table.calibration el tablero debe dimensionarse.")
    _compile_angular(profile, out, record)
    _compile_surface_inherent_al(profile, out, record)
    _compile_hardening(profile, out, record)
    out.setdefault("rdsr_relative_standard_uncertainty", None)
    _check_tube_consistency(out)
    if "extra_v1" in profile:
        if not isinstance(profile["extra_v1"], dict):
            raise InputError("extra_v1 debe ser un objeto.")
        _deep_merge(out, profile["extra_v1"])
    out["_characterization"] = {"profile_schema": PROFILE_SCHEMA, "items": record,
                                "counts": {s: sum(1 for r in record if r["status"] == s) for s in STATUSES}}
    return out


def _check_unknown_keys(profile: dict) -> None:
    known = {f.path for f in FIELDS} | SPECIAL_PATHS | {"table.transmission.angular"}
    prefixes = {p for path in known for p in (".".join(path.split(".")[:i]) for i in range(1, len(path.split("."))))}
    def walk(node: dict, prefix: str):
        for key, value in node.items():
            if str(key).startswith("_"):
                continue
            path = f"{prefix}.{key}" if prefix else key
            if path in known:
                continue
            if path in prefixes and isinstance(value, dict):
                walk(value, path)
                continue
            raise InputError(f"Campo desconocido: {path}. Compruebe la ortografía (los comentarios empiezan por '_').")
    for section in SECTIONS:
        if isinstance(profile.get(section), dict):
            walk(profile[section], section)


def _check_plain(raw, field: Field) -> None:
    schema = field.schema or {}
    if "enum" in schema and raw not in schema["enum"]:
        raise InputError(f"{field.path}: valor admitido {schema['enum']}.")
    kinds = schema.get("type")
    if kinds == "number":
        _finite(raw, field.path, positive=schema.get("exclusiveMinimum") == 0)
    elif kinds == "string" and not isinstance(raw, str):
        raise InputError(f"{field.path}: se requiere texto.")
    elif kinds == "boolean" and not isinstance(raw, bool):
        raise InputError(f"{field.path}: se requiere true o false.")
    elif kinds == "array" and not isinstance(raw, list):
        raise InputError(f"{field.path}: se requiere una lista.")
    elif kinds == "object" and not isinstance(raw, dict):
        raise InputError(f"{field.path}: se requiere un objeto.")


def _record(path: str, datum: dict, field: Field) -> dict:
    return {"path": path, "value": datum["value"], "unit": field.unit, "status": datum["status"], "source": datum["source"],
            "relative_standard_uncertainty": datum["relative_standard_uncertainty"]}


def _compile_angular(profile: dict, out: dict, record: list) -> None:
    raw = _get(profile, ("table", "transmission", "angular"))
    if raw is None:
        raise InputError("Falta el campo obligatorio table.transmission.angular.")
    name = "table.transmission.angular"
    if not isinstance(raw, dict) or raw.get("model") not in ("constant", "slab", "table"):
        raise InputError(f"{name}: model debe ser constant, slab o table.")
    model = raw["model"]
    allowed = {"model", "status", "source", "relative_standard_uncertainty", "identifier", "_ayuda", "_comment"} | (
        {"value"} if model == "constant" else {"axes", "grid"} if model == "table" else set())
    if set(raw) - allowed:
        raise InputError(f"{name}: claves no admitidas con model={model}: {sorted(set(raw) - allowed)}.")
    base = {"value": 1., **{k: raw[k] for k in ("status", "source", "relative_standard_uncertainty", "identifier") if k in raw}}
    datum = _read_datum(base, name, schema=None)
    identifier = datum["identifier"]
    u = datum["relative_standard_uncertainty"]
    if model == "constant":
        value = _finite(raw.get("value"), f"{name}.value", positive=True)
        factor = {"value": value, "provenance": datum["source"], "identifier": identifier or "ANGULAR", "relative_standard_uncertainty": u}
        shown = value
    elif model == "slab":
        t0 = out["factors"]["table_normal"]["value"]
        factor = {"axes": {"table_angle_deg": list(SLAB_ANGLES)}, "grid": slab_grid(t0), "provenance": datum["source"],
                  "identifier": identifier or f"SLAB-T0.{round(t0*100):02d}", "relative_standard_uncertainty": u}
        shown = t0
    else:
        factor = {"axes": raw.get("axes"), "grid": raw.get("grid"), "provenance": datum["source"],
                  "identifier": identifier or "ANGULAR-TABLE", "relative_standard_uncertainty": u}
        shown = None
    out.setdefault("factors", {})["table_angular"] = factor
    record.append({"path": name, "value": shown, "unit": "", "status": datum["status"], "source": datum["source"],
                   "relative_standard_uncertainty": u, "model": model})


def _compile_surface_inherent_al(profile: dict, out: dict, record: list) -> None:
    raw = _get(profile, ("dosimetry", "surface_factors"))
    if raw is None:
        return
    spec = deepcopy(raw)
    if "inherent_al_mm" in spec:
        if not isinstance(spec["inherent_al_mm"], dict):
            raise InputError("dosimetry.surface_factors.inherent_al_mm: se requiere valor, estado y fuente.")
        datum = _read_datum(spec["inherent_al_mm"], "dosimetry.surface_factors.inherent_al_mm", schema=_POS)
        spec["inherent_al_mm"] = datum["value"]
        record.append({"path": "dosimetry.surface_factors.inherent_al_mm", "value": datum["value"], "unit": "mm Al",
                       "status": datum["status"], "source": datum["source"],
                       "relative_standard_uncertainty": datum["relative_standard_uncertainty"]})
    out["surface_factors"] = spec


def _compile_hardening(profile: dict, out: dict, record: list) -> None:
    raw = _get(profile, ("table", "hardening"))
    if raw is None:
        return
    if not isinstance(raw, dict) or set(raw) - {"table", "equivalent_al_mm", "_ayuda", "_comment"} or not {"table", "equivalent_al_mm"} <= set(raw):
        raise InputError("table.hardening: se requieren table y equivalent_al_mm (valor/estado/fuente).")
    datum = _read_datum(raw["equivalent_al_mm"], "table.hardening.equivalent_al_mm", schema=_POS)
    out["table_hardening"] = {"table": raw["table"], "equivalent_al_mm": datum["value"], "equivalent_al_source": datum["source"]}
    record.append({"path": "table.hardening.equivalent_al_mm", "value": datum["value"], "unit": "mm Al", "status": datum["status"],
                   "source": datum["source"], "relative_standard_uncertainty": datum["relative_standard_uncertainty"]})


def _check_tube_consistency(out: dict) -> None:
    tube = out.get("tube_characterization", {}).get("fixed_effective_al_mm")
    surface = out.get("surface_factors", {}).get("inherent_al_mm")
    if tube is not None and surface is not None and not math.isclose(float(tube), float(surface), abs_tol=1e-8):
        raise InputError("tube.fixed_effective_al_mm y dosimetry.surface_factors.inherent_al_mm deben coincidir "
                         f"({tube:g} frente a {surface:g} mm Al).")
    angle = out.get("tube_characterization", {}).get("anode_angle_deg")
    expected = out.get("surface_factors", {}).get("expected_anode_angle_deg")
    if angle is not None and expected is not None and not math.isclose(float(angle), float(expected), abs_tol=1e-8):
        raise InputError("tube.anode_angle_deg y dosimetry.surface_factors.expected_anode_angle_deg deben coincidir.")


# ------------------------------------------------------------------ migrate v1 -> v2
def migrate_v1(v1: dict) -> dict:
    """Build a v2 profile from a v1 one. Statuses are 'assumed' until a person reviews them; nothing is lost."""
    if is_v2(v1):
        raise InputError("El perfil ya está en formato v2.")
    profile: dict[str, Any] = {"profile_schema": PROFILE_SCHEMA}
    for field in FIELDS:
        if not _has(v1, field.target):
            continue
        value = _get(v1, field.target)
        if field.kind == "plain":
            if value is not None:
                _set(profile, _dotted(field.path), deepcopy(value))
        elif field.kind == "datum_number":
            if value is not None:
                _set(profile, _dotted(field.path), {"value": value, "status": "assumed", "source": MIGRATED_SOURCE})
        else:
            if not isinstance(value, dict) or "value" not in value:
                raise InputError(f"El factor {'.'.join(field.target)} no es escalar: no se puede migrar automáticamente.")
            datum = {"value": value["value"], "status": "assumed", "source": value.get("provenance") or MIGRATED_SOURCE}
            for key in ("identifier", "relative_standard_uncertainty"):
                if value.get(key) is not None:
                    datum[key] = value[key]
            _set(profile, _dotted(field.path), datum)
    angular = _get(v1, ("factors", "table_angular"))
    if isinstance(angular, dict):
        profile.setdefault("table", {}).setdefault("transmission", {})["angular"] = _angular_to_v2(angular, _get(v1, ("factors", "table_normal")))
    sf = _get(v1, ("surface_factors",))
    if isinstance(sf, dict) and "inherent_al_mm" in sf:
        spec = deepcopy(sf)
        spec["inherent_al_mm"] = {"value": sf["inherent_al_mm"], "status": "assumed", "source": sf.get("provenance") or MIGRATED_SOURCE}
        profile["dosimetry"]["surface_factors"] = spec
    th = _get(v1, ("table_hardening",))
    if isinstance(th, dict) and "equivalent_al_mm" in th:
        profile["table"]["hardening"] = {"table": th["table"], "equivalent_al_mm": {
            "value": th["equivalent_al_mm"], "status": "assumed", "source": th.get("equivalent_al_source") or MIGRATED_SOURCE}}
    rest = _residual(v1, _strip_record(compile_profile({**profile, "extra_v1": {}})))
    if rest:
        profile["extra_v1"] = rest
    if _strip_record(compile_profile(profile)) != _strip_record(v1):
        raise InputError("La migración no es fiel al original; no se escribe un perfil que cambie el cálculo.")
    return profile


def _angular_to_v2(angular: dict, normal: Any) -> dict:
    common = {"status": "assumed", "source": angular.get("provenance") or MIGRATED_SOURCE}
    for key in ("identifier", "relative_standard_uncertainty"):
        if angular.get(key) is not None:
            common[key] = angular[key]
    if "value" in angular:
        return {"model": "constant", "value": angular["value"], **common}
    axes = angular.get("axes", {}).get("table_angle_deg")
    if (isinstance(normal, dict) and "value" in normal and axes == list(SLAB_ANGLES)
            and angular.get("grid") == slab_grid(normal["value"])):
        return {"model": "slab", **common}
    return {"model": "table", "axes": deepcopy(angular.get("axes")), "grid": deepcopy(angular.get("grid")), **common}


def _strip_record(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "_characterization"}


# ------------------------------------------------------------------ loading
def compile_if_v2(data: dict) -> dict:
    return compile_profile(data) if is_v2(data) else data


def looks_like_equipment(data: Any) -> bool:
    """Equipment JSON in either format; used by the launcher to find the profile in a case folder."""
    if not isinstance(data, dict):
        return False
    return is_v2(data) or all(k in data for k in ("version", "manufacturer", "model", "geometry", "factors"))


# ------------------------------------------------------------------ JSON Schema
def _datum_schema(value_schema: dict | None, description: str, unit: str) -> dict:
    value = dict(value_schema or {"type": "number"})
    value["description"] = f"Valor{f' ({unit})' if unit else ''}."
    return {"type": "object", "description": description, "required": ["value", "status", "source"], "additionalProperties": False,
            "properties": {
                "value": value,
                "status": {"enum": list(STATUSES), "description": " · ".join(f"{k}: {v}" for k, v in STATUSES.items())},
                "source": {"type": "string", "minLength": 1, "description": "De dónde procede el dato: medida, documento o referencia."},
                "relative_standard_uncertainty": {"type": ["number", "null"], "minimum": 0, "description": "Incertidumbre estándar relativa (0,02 = 2 %)."},
                "identifier": {"type": "string", "description": "Identificador del dato en los informes."}}}


def build_schema() -> dict:
    sections: dict[str, dict] = {s: {"type": "object", "additionalProperties": False, "properties": {}, "required": []} for s in SECTIONS}
    descriptions = {"identification": "Qué equipo es y qué versión de caracterización.", "geometry": "Distancias y convenciones del arco.",
                    "table": "Tablero, calibración geométrica y transmisión de la mesa.", "tube": "Tubo, filtración y salida.",
                    "dosimetry": "Medio de la dosis y factores dosimétricos."}
    for s in SECTIONS:
        sections[s]["description"] = descriptions[s]

    def ensure(node: dict, parts: list[str]) -> dict:
        for part in parts:
            node = node["properties"].setdefault(part, {"type": "object", "additionalProperties": False, "properties": {}})
        return node

    def add(path: str, schema: dict, required: bool):
        parts = path.split(".")
        parent = ensure(sections[parts[0]], parts[1:-1])
        parent["properties"][parts[-1]] = schema
        if required:
            parent.setdefault("required", []).append(parts[-1])

    for f in FIELDS:
        how = f" Cómo obtenerlo: {f.how}" if f.how else ""
        if f.kind == "plain":
            schema = {**(f.schema or {}), "description": f.help + (f" ({f.unit})" if f.unit else "") + how}
        else:
            schema = _datum_schema(f.schema, f.help + how, f.unit)
        add(f.path, schema, f.required)
    add("table.transmission.angular", {
        "type": "object", "required": ["model", "status", "source"], "description":
        "Corrección angular de la transmisión. constant: valor fijo. slab: lámina T0^(1/cos θ − 1) con T0 de la transmisión normal. "
        "table: tabla medida (axes.table_angle_deg y grid). Medir a 0°, 30° y 45° como mínimo; si no se mide, slab es un supuesto.",
        "properties": {"model": {"enum": ["constant", "slab", "table"]}, "value": {"type": "number", "exclusiveMinimum": 0},
                       "axes": {"type": "object"}, "grid": {"type": "array"}, "status": {"enum": list(STATUSES)},
                       "source": {"type": "string", "minLength": 1}, "identifier": {"type": "string"},
                       "relative_standard_uncertainty": {"type": ["number", "null"], "minimum": 0}}}, True)
    surface = sections["dosimetry"]["properties"]["surface_factors"]
    surface["properties"] = {"inherent_al_mm": _datum_schema(_POS, "Aluminio efectivo de la familia de tablas.", "mm Al")}
    hardening = sections["table"]["properties"]["hardening"]
    hardening["properties"] = {"table": {"type": "string"}, "equivalent_al_mm": _datum_schema(_POS, "Aluminio equivalente de tablero y colchoneta a incidencia normal.", "mm Al")}
    hardening["required"] = ["table", "equivalent_al_mm"]
    for s in sections.values():
        s["required"] = sorted(set(s.get("required", [])))
        if not s["required"]:
            del s["required"]
        for sub in s["properties"].values():
            if isinstance(sub, dict) and "required" in sub:
                sub["required"] = sorted(set(sub["required"]))
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Perfil de equipo de DermaDose (v2)",
            "description": "Un archivo que caracteriza el equipo: cada dato lleva su valor, su estado (medido, fabricante, literatura o supuesto) y su fuente.",
            "type": "object", "required": ["profile_schema", *REQUIRED_SECTIONS], "additionalProperties": False,
            "patternProperties": {"^_": {}},
            "properties": {"$schema": {"type": "string"}, "profile_schema": {"const": PROFILE_SCHEMA},
                           **sections,
                           "extra_v1": {"type": "object", "description": "Opciones del formato interno aún sin campo propio (política del lanzador, paciente de demostración…). Se fusionan tal cual."}}}


# ------------------------------------------------------------------ check report
def _validate_components(compiled: dict, base: Path) -> list[str]:
    """Build the real objects the profile defines. Case inputs (patient, registration, RDSR) are not needed."""
    from .config import Factor
    from .reference_frames import configure_table
    for name, spec in compiled["factors"].items():
        Factor.from_dict(name, spec)
    if "table_calibration" in compiled["geometry"]:
        geometry = deepcopy(compiled["geometry"])
        configure_table(geometry, base)
    checked = ["factores", "geometría"] + (["calibración de la mesa"] if "table_calibration" in compiled["geometry"] else [])
    if "surface_factors" in compiled:
        from .surface_factors import make_event_provider
        make_event_provider(deepcopy(compiled["surface_factors"]), base_directory=base)
        checked.append("tablas espectrales")
    if "tube_heel" in compiled:
        from .heel import HeelModel
        HeelModel.from_config(compiled["tube_heel"], base_directory=base)
        checked.append("efecto talón")
    if "table_hardening" in compiled:
        from .hardening import HardeningModel
        HardeningModel.from_config(compiled["table_hardening"], base_directory=base)
        checked.append("endurecimiento por mesa")
    return checked


def check(profile: dict, base_directory: Path = Path(".")) -> dict:
    """Compile, validate and describe what is measured, declared, assumed or missing.

    Relative paths (tables, datasets) are resolved from `base_directory`, normally the profile's folder.
    A profile with its own patient (synthetic demos) is validated whole by the engine; otherwise the components
    it defines are validated, and the rest happens when a case is calculated.
    """
    from .config import Equipment
    base = Path(base_directory)
    compiled = compile_profile(profile)
    warnings: list[str] = []
    if "patient" in compiled:
        warnings = list(Equipment.from_dict(compiled, base_directory=base).warnings)
        validated = ["perfil completo en el motor"]
    else:
        validated = _validate_components(compiled, base)
    record = compiled["_characterization"]["items"]
    guides = {f.path: f for f in FIELDS}
    present = {r["path"] for r in record}
    for item in record:
        field = guides.get(item["path"])
        item["how"] = field.how if field else ""
        item["needs_attention"] = item["status"] in ("assumed", "literature")
    missing = [{"path": f.path, "help": f.help, "how": f.how} for f in FIELDS
               if f.kind != "plain" and not f.required and f.path not in present and f.how]
    return {"valid": True, "profile_version": compiled.get("version"), "counts": compiled["_characterization"]["counts"],
            "validated": validated, "items": record, "not_declared": missing, "configuration_warnings": warnings,
            "scope": "Comprueba coherencia y procedencia. No valida el equipo: los datos supuestos o de literatura no sustituyen a una medida."
                     + ("" if "patient" in compiled else " La comprobación completa ocurre al calcular un caso, que aporta el paciente, el registro y el RDSR.")}


def format_report(report: dict) -> str:
    lines = [f"Perfil {report['profile_version']}: coherente. Comprobado: {', '.join(report['validated'])}.", ""]
    lines.append("Estado de los datos de caracterización: " + ", ".join(f"{STATUSES[k]} {v}" for k, v in report["counts"].items()) + ".")
    lines.append("")
    for item in report["items"]:
        mark = "!" if item["needs_attention"] else " "
        value = "" if item["value"] is None else f" = {item['value']:g}{(' ' + item['unit']) if item['unit'] else ''}"
        model = f" [modelo {item['model']}]" if item.get("model") else ""
        u = "" if item["relative_standard_uncertainty"] is None else f" (u = {100*item['relative_standard_uncertainty']:g} %)"
        source = item["source"] if len(item["source"]) <= 110 else item["source"][:107].rstrip()+"…"
        lines.append(f" {mark} {item['path']}{value}{model}{u} · {item['status']} · {source}")
        if item["needs_attention"] and item["how"]:
            lines.append(f"      cómo medirlo: {item['how']}")
    if report["not_declared"]:
        lines += ["", "Sin declarar (el cálculo no los usa o usa un valor por defecto):"]
        for item in report["not_declared"]:
            lines.append(f"   - {item['path']}: {item['help']}")
            lines.append(f"      cómo obtenerlo: {item['how']}")
    for warning in report["configuration_warnings"]:
        lines.append(f"Aviso: {warning}")
    lines += ["", report["scope"]]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="Validar un perfil e informar de qué está medido, supuesto o sin declarar")
    c.add_argument("profile", type=Path)
    c.add_argument("--json", action="store_true", help="Salida en JSON")
    m = sub.add_parser("migrate", help="Convertir un perfil del formato interno (v1) al formato v2")
    m.add_argument("profile", type=Path)
    m.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("schema", help="Escribir el esquema JSON para autocompletar en el editor")
    s.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "check":
            data = json.loads(args.profile.read_text(encoding="utf-8-sig"))
            if not is_v2(data):
                parser.exit(2, "El archivo está en el formato anterior. Conviértalo con: python -m skindose_verifier.equipment_profile migrate\n")
            report = check(data, args.profile.resolve().parent)
            print(json.dumps(report, indent=1, ensure_ascii=False) if args.json else format_report(report))
        elif args.command == "migrate":
            if args.out.exists():
                parser.exit(2, "El archivo de salida ya existe; no se sobrescribe.\n")
            v2 = migrate_v1(json.loads(args.profile.read_text(encoding="utf-8-sig")))
            args.out.write_text(json.dumps(v2, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
            print(f"Perfil v2 escrito en {args.out}. Todos los datos figuran como 'assumed': revise cada estado y fuente.")
            if args.out.resolve().parent != args.profile.resolve().parent:
                print("Aviso: las rutas relativas (tablas, dataset_directory, calibración) se conservan tal cual; "
                      "coloque el perfil en la misma carpeta que el original o ajústelas.")
        else:
            if args.out.exists():
                parser.exit(2, "El archivo de salida ya existe; no se sobrescribe.\n")
            args.out.write_text(json.dumps(build_schema(), indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
            print(args.out)
    except (InputError, ValueError, OSError) as exc:
        parser.exit(2, str(exc)+"\n")


if __name__ == "__main__":
    main()
