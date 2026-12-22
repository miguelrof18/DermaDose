"""Equipment profile in the simplified format (DermaDose profile 1).

One JSON file per angiography system, up to eight blocks:

    device, geometry, beam, calibration, table, patient, dosimetry, default_factors

Each profile is complete and standalone: nothing is inherited from another
profile, and a field the calculation needs must be written. A number may be written
bare (25) or with its origin ({"value": 25, "source": "medido 2026-11"}); a
value without "source" is reported as assumed.

``to_internal`` translates the profile to the configuration the engine reads, so
existing internal profiles keep working unchanged. Format description:
docs/perfil_equipo.md.
"""
from __future__ import annotations

import json
import math
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from dermadose import DATA_DIR
from dermadose.domain import InputError
from dermadose.entrada import default_factors

PACKAGE_DATA = DATA_DIR
GENERIC = PACKAGE_DATA/"perfil_generico.json"
RETIRED = {
    "device": ("service",),
    "dosimetry": ("aluminium_fallback",),
    # El maniquí se ancla siempre por los hombros (shoulders_from_head_edge_mm); estos ya no se usan.
    "patient": ("phantom_anchor", "head_from_head_edge_mm"),
}
BLOCKS = ("device", "geometry", "beam", "calibration", "table", "patient", "dosimetry", "default_factors")
FIELDS = {
    "device": {"name", "institution", "manufacturer", "model", "notes"},
    "geometry": {"source_to_isocenter_mm", "reference_point_from_isocenter_mm", "field_size_at", "collimation",
                 "angle_signs", "source_to_detector_mm"},
    "beam": {"anode_angle_deg", "fixed_filtration_mm_al", "al_with_cu_filter_mm", "hvl_measured", "spectral_dataset"},
    "calibration": {"cf"},
    "table": {"size_mm", "readings_to_motion", "reference", "tabletop", "mattress", "transmission"},
    "patient": {"shoulders_from_head_edge_mm"},
    "dosimetry": {"surface_factors", "scatter_kernel"},
    "default_factors": {"cf", "table_transmission", "backscatter", "water_air", "always"},
}
POSTURES = {"supine_head_first": "HFS", "supine_feet_first": "FFS", "prone_head_first": "HFP", "prone_feet_first": "FFP"}
HVL_TOLERANCE = 0.05
# Al fijo nominal que se usa solo si el perfil no lo declara y sus CHR medidas no permiten ajustarlo
# (siempre con aviso y marcado como supuesto).
AL_FIJO_SUPUESTO_MM = 3.1


MATTRESS_DENSITY = 0.05   # g/cm3, espuma de poliuretano sin comprimir (supuesta si el perfil no la da)


def is_simple_profile(data: Any) -> bool:
    """True for the simplified format: no internal 'factors' block and at least one profile block."""
    return isinstance(data, dict) and "factors" not in data and any(k in data for k in (*BLOCKS, "extends"))


def _value(x):
    return x["value"] if isinstance(x, dict) and "value" in x else x


def _source(x) -> str | None:
    return x.get("source") if isinstance(x, dict) else None


def _merge(base: dict, over: dict) -> dict:
    out = deepcopy(base)
    for key, value in over.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict) and "value" not in value:
            out[key] = _merge(out[key], value)
        else:
            out[key] = deepcopy(value)
    return out


def _without_blanks(profile: dict) -> dict:
    """Drop what a template leaves for the user: fields set to null and notes ("_ayuda", any key
    starting with "_") inside the blocks. A null field is the same as an absent one."""
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if v is not None and not str(k).startswith("_")}
        return value
    return {k: (clean(v) if k in BLOCKS else v) for k, v in profile.items()}


def load_profile(data: dict) -> dict:
    """The profile as written. Each profile is complete and standalone: nothing is inherited from
    another profile, so a field that the calculation needs and is not written is an error."""
    if "extends" in data:
        raise InputError("Perfil: «extends» ya no se admite. Cada perfil es completo e independiente: "
                         "quite la línea «extends» y escriba en el perfil todos los campos.")
    return _without_blanks({k: v for k, v in data.items() if not str(k).startswith("_")})


TABLE_SUBFIELDS = {
    "tabletop": {"thickness_mm", "density_g_cm3"},
    "mattress": {"thickness_mm", "density_g_cm3", "material", "attenuates"},
    "transmission": {"model", "t0", "kvp", "cu_mm"},
}


def _old_table_format(table: dict) -> None:
    """Error claro para perfiles con la mesa en el formato anterior."""
    viejos = [k for k in ("mattress_mm",) if k in table] + [
        f"transmission.{k}" for k in ("thickness_mm", "density_g_cm3", "mattress_density_g_cm3", "mattress_material")
        if k in (table.get("transmission") or {})]
    if viejos:
        raise InputError(f"Perfil: formato de mesa antiguo ({', '.join(viejos)}). Ahora el tablero va en "
                         "table.tabletop {thickness_mm, density_g_cm3}, la colchoneta en table.mattress "
                         "{thickness_mm, density_g_cm3, material} y table.transmission solo lleva el modelo "
                         "(y t0, kvp, cu_mm si se mide). Véase equipos/plantilla_equipo.json.")


def _table_internal(table: dict) -> dict:
    """Traduce la mesa del perfil (tablero, colchoneta y modelo de transmisión, cada uno en su bloque)
    a los nombres que usa el cálculo."""
    for bloque, campos in TABLE_SUBFIELDS.items():
        valor = table.get(bloque)
        if valor is not None and not isinstance(valor, dict):
            raise InputError(f"Perfil: table.{bloque} debe ser un bloque {{...}} con {sorted(campos)}.")
        extra = set(valor or {}) - campos
        if extra:
            raise InputError(f"Perfil: campos desconocidos en table.{bloque}: {sorted(extra)}.")
    out = {k: v for k, v in table.items() if k not in ("tabletop", "mattress")}
    tr = dict(table.get("transmission") or {})
    top, mat = table.get("tabletop") or {}, table.get("mattress") or {}
    for clave, destino in (("thickness_mm", "thickness_mm"), ("density_g_cm3", "density_g_cm3")):
        if clave in top:
            tr[destino] = top[clave]
    if mat:
        if "thickness_mm" not in mat:
            raise InputError("Perfil: falta table.mattress.thickness_mm (espesor de la colchoneta sin carga; 0 si no hay).")
        out["mattress_mm"] = mat["thickness_mm"]
        if "density_g_cm3" in mat:
            tr["mattress_density_g_cm3"] = mat["density_g_cm3"]
        if "material" in mat:
            tr["mattress_material"] = mat["material"]
        if "attenuates" in mat:
            value = _value(mat["attenuates"])
            if isinstance(value, str) and value.lower() in ("true", "false"):
                value = value.lower() == "true"      # lo que guarda el desplegable del editor
            if not isinstance(value, bool):
                raise InputError("Perfil: table.mattress.attenuates debe ser true o false.")
            tr["mattress_attenuates"] = value
    out["transmission"] = tr
    return out


def _table_assumed(table: dict) -> list[str]:
    """Datos de la mesa sin origen ("source"): se avisan como supuestos."""
    numeric = {"tabletop": ("thickness_mm", "density_g_cm3"), "mattress": ("thickness_mm", "density_g_cm3"),
               "transmission": ("t0",)}
    out = [f"table.{b}.{k}" for b, keys in numeric.items() for k in keys
           if k in (table.get(b) or {}) and _source(table[b][k]) is None]
    # Solo una T0 medida (con su origen) caracteriza la transmisión; un espesor equivalente o el
    # ajuste de DeLorenzo son supuestos, y así entra en el presupuesto de incertidumbre.
    tr = table.get("transmission") or {}
    if not ("t0" in tr and _source(tr["t0"]) is not None and str(_value(tr.get("model", "chr"))).lower() == "chr"):
        out.insert(0, "table.transmission")
    return out


def _mattress_free(table: dict):
    """table.mattress_mm: espesor de la colchoneta sin carga (mm). El espesor bajo el paciente no se
    escribe: lo fija el programa al colocar al paciente (caso.MATTRESS_LOADED_FRACTION: rígida, todo el espesor)."""
    value = table.get("mattress_mm")
    if isinstance(value, dict) and "value" not in value:
        raise InputError("Perfil: table.mattress_mm es ahora un único valor, el espesor de la colchoneta sin carga "
                         "(mm), p. ej. {\"value\": 65, \"source\": \"medido\"}. El espesor bajo el paciente lo calcula "
                         "el programa: quite \"free\" y \"loaded\".")
    return value


def _check_fields(profile: dict) -> None:
    unknown = [k for k in profile if k not in BLOCKS and not k.startswith("_")]
    if unknown:
        raise InputError(f"Perfil: bloques desconocidos {unknown}; los válidos son {list(BLOCKS)}.")
    for block in BLOCKS:
        # Campos que existieron y ya no se usan: se ignoran para que los perfiles antiguos sigan valiendo.
        for viejo in RETIRED.get(block, ()):
            profile.get(block, {}).pop(viejo, None)
        if block == "table":
            _old_table_format(profile.get("table", {}))
        extra = set(profile.get(block, {})) - FIELDS[block]
        if block == "patient":
            # Older profiles may explicitly specify the fallback for an RDSR without posture.
            extra.discard("posture")
        if extra:
            raise InputError(f"Perfil: campos desconocidos en {block}: {sorted(extra)}.")


def _positive(x, name):
    v = _value(x)
    try:
        v = float(v)
    except (TypeError, ValueError) as exc:
        raise InputError(f"Perfil: {name} debe ser un número.") from exc
    if not math.isfinite(v) or v <= 0:
        raise InputError(f"Perfil: {name} debe ser positivo.")
    return v


def _spectral_dataset(beam: dict, base_directory: Path, characterization: dict | None = None) -> Path:
    """Tables of B and f for the beam block: declared, shipped with the package, or built for this tube.

    Tables are built (once, then cached) only when no shipped dataset has this anode
    angle and these aluminium families; that needs SpekPy.
    """
    if beam.get("spectral_dataset"):
        path = Path(beam["spectral_dataset"])
        return path if path.is_absolute() else (Path(base_directory)/path).resolve()
    fixed = float(_value(beam["fixed_filtration_mm_al"]))
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    angle = float(_value(beam["anode_angle_deg"]))
    for directory in sorted(PACKAGE_DATA.glob("derived_*")):
        meta_path = directory/"metadata.json"
        if not meta_path.is_file():
            continue
        spectra = json.loads(meta_path.read_text(encoding="utf-8")).get("spectra", [])
        if not spectra:
            continue
        families = {round(float(s["total_al_mm"]), 2) for s in spectra}
        angles = {float(s.get("anode_angle_deg", float("nan"))) for s in spectra}
        if (any(abs(a - angle) <= 0.5 for a in angles) and round(fixed, 2) in families
                and (with_cu == 0 or round(fixed + with_cu, 2) in families)):
            return directory
    from dermadose.haz.beam_characterization import ensure_dataset
    try:
        return ensure_dataset(angle, fixed, with_cu, characterization=characterization)
    except InputError as exc:
        raise InputError(
            f"Perfil: no hay tablas espectrales con ánodo de {angle:g}° y {fixed:g} mm de Al fijo"
            + (f" (y {fixed + with_cu:g} mm con Cu)" if with_cu else "") + f" y no se pueden generar: {exc}") from exc


def _hvl_report(beam: dict, directory: Path) -> tuple[list[dict], list[str]]:
    """Compare measured HVL with the HVL of the tables used for B, f and the table transmission."""
    from dermadose.haz.table_attenuation import HVLTable
    rows, warnings = [], []
    measured = beam.get("hvl_measured") or []
    if not measured:
        return rows, warnings
    table = HVLTable(directory)
    fixed = float(_value(beam["fixed_filtration_mm_al"]))
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    for m in measured:
        kvp, cu, hvl = float(m["kvp"]), float(m.get("cu_mm", 0.)), float(m["hvl_mm_al"])
        try:
            model = table.at(kvp, cu, fixed + (with_cu if cu > 0 else 0.))
        except InputError:
            rows.append(dict(kvp=kvp, cu_mm=cu, measured_mm_al=hvl, model_mm_al=None, relative_difference=None))
            continue
        diff = model/hvl - 1
        rows.append(dict(kvp=kvp, cu_mm=cu, measured_mm_al=hvl, model_mm_al=round(model, 3),
                         relative_difference=round(diff, 4)))
        if abs(diff) > HVL_TOLERANCE:
            warnings.append(f"CHR a {kvp:g} kV y {cu:g} mm Cu: medida {hvl:g} mm Al, modelo {model:.2f} mm Al "
                            f"({100*diff:+.1f} %); revise beam.fixed_filtration_mm_al o al_with_cu_filter_mm.")
    return rows, warnings


def _csv_sha256(directory: Path) -> str | None:
    from dermadose.haz.beam_characterization import csv_sha256
    return csv_sha256(directory)


def _characterize_beam(profile: dict, own: dict) -> dict:
    """Fit the fixed aluminium when the user's profile gives HVL but not the aluminium.

    Changes ``profile`` in place: the fitted value enters beam.fixed_filtration_mm_al
    with its origin, and, unless the user chose otherwise, the B and f tables become
    the spectral ones of this tube. Returns the record kept in the results.
    """
    beam, own_beam = profile["beam"], own.get("beam", {})
    angle = beam.get("anode_angle_deg")
    record = {"anode_angle_deg": _value(angle), "anode_angle_source": _source(angle) or "supuesto",
              "al_with_cu_filter_mm": _value(beam.get("al_with_cu_filter_mm", 0.))}
    if "fixed_filtration_mm_al" not in beam and beam.get("hvl_measured"):
        beam["fixed_filtration_mm_al"] = AL_FIJO_SUPUESTO_MM        # reserva si el ajuste no sale
        own_beam = {k: v for k, v in own_beam.items() if k != "fixed_filtration_mm_al"}
    if ("fixed_filtration_mm_al" in own_beam or not own_beam.get("hvl_measured")
            or own.get("dosimetry", {}).get("surface_factors") == "benmakhlouf_chr"):
        # Benmakhlouf por CHR usa directamente las CHR medidas: no hace falta ajustar el Al fijo.
        record.update(origin="declarado en el perfil",
                      fixed_filtration_mm_al=_value(beam["fixed_filtration_mm_al"]),
                      fixed_filtration_source=_source(beam["fixed_filtration_mm_al"]) or "supuesto")
        return record
    from dermadose.haz.beam_characterization import fit_with_benmakhlouf_table3, fitted_filtration
    # Never stops the run: whatever is missing or does not fit, the factors fall
    # back to table 3 of Benmakhlouf et al., with a warning that says why.
    chosen = own.get("dosimetry", {}).get("surface_factors")
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    reason = None
    if chosen == "benmakhlouf_2011":
        reason = "el perfil pide los factores de Benmakhlouf (dosimetry.surface_factors)"
    elif "anode_angle_deg" not in own_beam:
        reason = "el perfil no declara el ángulo del ánodo"
    else:
        try:
            fit = fitted_filtration(beam["hvl_measured"], float(_value(angle)), with_cu)
        except InputError as exc:
            reason = f"no se pudo caracterizar el haz con SpekPy ({exc})"
    if reason:
        record["reason"] = reason
        profile["dosimetry"] = {**profile["dosimetry"], "surface_factors": "benmakhlouf_2011"}
        warning = (f"Factores de Benmakhlouf (tabla 3) porque {reason}; con el ángulo del ánodo y SpekPy "
                   "se calcularían los del espectro de este tubo.")
        try:
            fit = fit_with_benmakhlouf_table3(beam["hvl_measured"], with_cu)
        except InputError as exc:
            record.update(origin="valor nominal supuesto (no declarado)",
                          fixed_filtration_mm_al=_value(beam["fixed_filtration_mm_al"]),
                          fixed_filtration_source=_source(beam["fixed_filtration_mm_al"]) or "supuesto",
                          warnings=[warning, f"Tampoco se pudo estimar el Al fijo con las CHR de la tabla 3 ({exc}); "
                                             f"se usa {_value(beam['fixed_filtration_mm_al'])} mm, supuesto."])
            return record
        beam["fixed_filtration_mm_al"] = {
            "value": fit["fixed_filtration_mm_al"],
            "source": f"estimado con las CHR de la tabla 3 de Benmakhlouf et al. ({reason})"}
        record.update(origin="estimado con las CHR de la tabla 3 de Benmakhlouf",
                      fixed_filtration_mm_al=fit["fixed_filtration_mm_al"],
                      fixed_filtration_source=beam["fixed_filtration_mm_al"]["source"],
                      fit={k: fit[k] for k in ("objective", "rms_fit_relative", "fit_voltages_kvp", "hvl", "generator")},
                      warnings=[warning] + list(fit["warnings"]))
        return record
    n = len(fit["fit_voltages_kvp"])
    beam["fixed_filtration_mm_al"] = {
        "value": fit["fixed_filtration_mm_al"],
        "source": f"ajustado a las CHR sin Cu a {n} tensiones (SpekPy {fit['spekpy_version']}, ánodo de {float(_value(angle)):g}°)"}
    if chosen is None:
        profile["dosimetry"] = {**profile["dosimetry"], "surface_factors": "spectral"}
    record.update(origin="ajustado a las CHR medidas", fixed_filtration_mm_al=fit["fixed_filtration_mm_al"],
                  fixed_filtration_source=beam["fixed_filtration_mm_al"]["source"],
                  fit={k: fit[k] for k in ("objective", "rms_fit_relative", "fit_voltages_kvp", "hvl", "generator",
                                           "spekpy_version", "cache")},
                  warnings=list(fit["warnings"]))
    return record


def _cf_factor(cf) -> dict:
    source = _source(cf) or "assumed"
    value = _value(cf)
    if isinstance(value, list):
        points = sorted((float(p["kvp"]), _positive(p["cf"], "cf")) for p in value)
        if len(points) < 2:
            raise InputError("Perfil: una lista de cf necesita al menos dos tensiones.")
        return {"axes": {"kvp": [k for k, _ in points]}, "grid": [v for _, v in points],
                "provenance": source, "identifier": "PROFILE-CF-KVP", "relative_standard_uncertainty": None}
    return {"value": _positive(value, "calibration.cf"), "provenance": source,
            "identifier": "PROFILE-CF", "relative_standard_uncertainty": None}


def _surface_specification(profile: dict, base_directory: Path, characterization: dict):
    """(surface_factors, filas de comprobación de CHR, avisos) del haz que declara el perfil."""
    beam, dos = profile["beam"], profile["dosimetry"]
    fixed = _positive(beam["fixed_filtration_mm_al"], "beam.fixed_filtration_mm_al")
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    common = {"target": "W", "field_shape_policy": "equal_area", "out_of_domain": "error",
              "incident_kerma_basis": "free_in_air_without_backscatter",
              "quality_basis": "event_kvp_filtration_proxy_at_surface",
              "allow_water_phantom_approximation": True, "aluminium_policy": "fixed_plus_event"}
    kind = dos.get("surface_factors", "benmakhlouf_2011")
    if kind == "spectral":
        try:
            directory = _spectral_dataset(beam, Path(base_directory), characterization)
        except InputError as exc:
            kind = "benmakhlouf_2011"
            characterization.setdefault("warnings", []).append(
                f"Factores de Benmakhlouf (tabla 3) en lugar de las tablas espectrales: {exc}")
    if kind == "spectral":
        surface = {"provider": "tabulated_water", "inherent_al_mm": fixed, "dataset_directory": str(directory),
                   "expected_anode_angle_deg": float(_value(beam["anode_angle_deg"])),
                   "provenance": _source(beam["fixed_filtration_mm_al"]) or "Al fijo supuesto", **common}
    elif kind == "benmakhlouf_2011":
        directory = PACKAGE_DATA/"benmakhlouf_2011"
        surface = {"provider": "benmakhlouf_2011", "inherent_al_mm": fixed,
                   "aluminium_interpolation": "linear_between_families",
                   "provenance": "Benmakhlouf et al. 2011, tabla 3", **common}
        surface["aluminium_fallback"] = "nearest_family"
    elif kind == "benmakhlouf_chr":
        directory = PACKAGE_DATA/"benmakhlouf_2011"
        if not beam.get("hvl_measured"):
            raise InputError("Perfil: Benmakhlouf por CHR necesita las CHR medidas (beam.hvl_measured).")
        surface = {"provider": "benmakhlouf_2011_hvl", "inherent_al_mm": fixed,
                   "hvl_measured": [{"kvp": float(m["kvp"]), "cu_mm": float(m.get("cu_mm", 0.) or 0.),
                                     "hvl_mm_al": float(m["hvl_mm_al"])} for m in beam["hvl_measured"]],
                   "provenance": "Benmakhlouf et al. 2011, tabla 3, por CHR medida y lado del campo"}
    else:
        raise InputError("Perfil: dosimetry.surface_factors debe ser 'spectral', 'benmakhlouf_2011' o 'benmakhlouf_chr'.")
    hvl_rows, hvl_warnings = ([], []) if kind == "benmakhlouf_chr" else _hvl_report(beam, directory)
    characterization.update(surface_factors=kind, tables=str(directory),
                            tables_csv_sha256=_csv_sha256(directory) if kind == "spectral" else None)
    hvl_warnings = characterization.get("warnings", []) + hvl_warnings
    return surface, hvl_rows, hvl_warnings


def _table_specification(tab: dict, table: dict, with_cu: float, mattress_free) -> dict:
    """table_attenuation del modelo que declara el perfil. Con espesor de carbono, fija también el de ``table``."""
    tr = tab["transmission"]
    model = str(_value(tr.get("model", "chr"))).lower()
    models = {"chr": "hvl_carbon_fibre", "delorenzo": "delorenzo_2018"}
    if model not in models:
        raise InputError(f"Perfil: table.transmission.model debe ser uno de {list(models)}.")
    attenuation = {"model": models[model], "al_with_cu_mm": with_cu}
    if model == "chr":
        if "density_g_cm3" not in tr:
            raise InputError("Perfil: falta table.tabletop.density_g_cm3, la densidad de la fibra de carbono del "
                             "tablero (g/cm3; 1,78 es la que da Bayer para Radimetrics).")
        attenuation["density_g_cm3"] = _positive(tr["density_g_cm3"], "table.tabletop.density_g_cm3")
    if model == "delorenzo":
        attenuation.update(identifier="DELORENZO-2018",
                           provenance=(_source(tr) or "Ajuste genérico de DeLorenzo et al. (2018), no medido en esta mesa"))
    elif "t0" not in tr and "thickness_mm" not in tr:
        raise InputError("Perfil: el modelo chr necesita table.tabletop.thickness_mm (espesor equivalente de carbono "
                         "del tablero) o table.transmission.t0 medida (tablero y colchoneta).")
    # thickness_mm prevalece sobre t0.
    elif "thickness_mm" not in tr:
        attenuation.update(t0_reference=float(_value(tr["t0"])), kvp_ref=float(_value(tr.get("kvp", 70))),
                           cu_ref=float(_value(tr.get("cu_mm", 0.4))),
                           identifier=f"HVL-CARBON-T{float(_value(tr['t0'])):.2f}",
                           provenance=(_source(tr) or "T0 supuesta, no medida en esta mesa")
                           + " | modelo de la CHR (Bayer/Radimetrics), ec. de docs/configuracion.md")
    else:
        carbon = _positive(_value(tr["thickness_mm"]), "table.tabletop.thickness_mm")
        # El espesor declarado es el de la mesa: la geometría (qué rayos la cruzan) usa el mismo,
        # no el tercer valor de size_mm.
        table["thickness_mm"] = carbon
        table["thickness_source"] = "table.tabletop.thickness_mm"
        attenuation.update(thickness_mm=carbon, identifier=f"HVL-CARBON-{carbon:g}MM",
                           provenance=(_source(tr.get("thickness_mm")) or f"Espesor equivalente de carbono del tablero supuesto: {carbon:g} mm")
                           + " | T0 calculada con el modelo de la CHR (Bayer/Radimetrics), ec. de docs/configuracion.md")
        # La colchoneta se añade aquí, no con t0 (que ya la incluye si se midió sobre ella).
        # attenuates = false: la colchoneta solo cuenta para colocar al paciente (su espesor), no atenúa.
        free = mattress_free
        if free is not None and float(_value(free)) > 0 and tr.get("mattress_attenuates", True):
            density = tr.get("mattress_density_g_cm3")
            attenuation["mattress"] = {
                "free_thickness_mm": float(_value(free)),
                "density_g_cm3": float(_value(density)) if density is not None else MATTRESS_DENSITY,
                "material": str(tr.get("mattress_material", "polyurethane")),
                "density_source": (_source(density) if density is not None else None)
                or f"supuesta: espuma de poliuretano de {MATTRESS_DENSITY} g/cm3 sin comprimir"}
    return attenuation


def _describe(exc: Exception) -> str:
    return f"falta el campo {exc.args[0]}" if isinstance(exc, KeyError) and exc.args else str(exc)


def _factor_specifications(profile, tab, table, with_cu, mattress_free, base_directory, characterization,
                           defaults, usage):
    """Factores de superficie y de la mesa: los caracterizados y, si faltan, fallan o el perfil lo pide,
    los de ``default_factors``. Anota en ``usage`` cuándo se usa cada factor por defecto."""
    beam, always = profile["beam"], defaults["always"]
    manual_surface, manual_table = "backscatter" in defaults, "table_transmission" in defaults
    forced = "el perfil pide usar siempre los factores por defecto"
    surface, rows, warnings, reason = None, [], [], None
    if always and manual_surface and manual_table:
        reason = forced      # nada depende del haz: no se caracteriza
    elif manual_surface and "fixed_filtration_mm_al" not in beam and not beam.get("hvl_measured"):
        reason = "el perfil no da la filtración fija ni las CHR"
    else:
        try:
            characterization.update(_characterize_beam(profile, profile))
            surface, rows, warnings = _surface_specification(profile, base_directory, characterization)
        except (InputError, KeyError) as exc:
            if not manual_surface:
                raise
            reason = f"no se pudo caracterizar el haz: {_describe(exc)}"
        else:
            if always and manual_surface:
                reason = forced
    if manual_surface:
        manual = {"k_bs": defaults["backscatter"], "k_f": defaults["water_air"],
                  "provenance": "factores por defecto del perfil"}
        mode = "always" if reason == forced else "missing" if reason else "fallback"
        usage["backscatter"] = usage["water_air"] = {"mode": mode, "reason": reason}
        if reason:
            characterization.setdefault("origin", "sin caracterizar")
            characterization.update(surface_factors="manual", tables=None, tables_csv_sha256=None)
            surface = {"provider": "manual", "reason": reason, **manual,
                       **({"characterized": surface} if surface is not None else {})}
        else:
            surface["default_factors"] = manual

    reason = None
    try:
        attenuation = _table_specification(tab, table, with_cu, mattress_free)
        if surface["provider"] == "manual" and "characterized" not in surface and not manual_table:
            raise InputError("Perfil: sin la filtración fija ni las CHR del haz no se puede calcular la transmisión de la "
                             "mesa. Escriba default_factors.table_transmission o complete beam.fixed_filtration_mm_al.")
        if surface["provider"] == "manual" and "characterized" not in surface:
            reason = "el perfil no da los datos del haz que necesita el modelo de transmisión"
    except (InputError, KeyError) as exc:
        if not manual_table:
            raise
        reason = _describe(exc)
    if manual_table:
        if always:
            reason = forced
        value = defaults["table_transmission"]
        usage["table_transmission"] = {"mode": "always" if always else "missing" if reason else "fallback", "reason": reason}
        if reason:
            attenuation = {"model": "manual", "value": value, "reason": reason, "al_with_cu_mm": with_cu,
                           "provenance": "factor por defecto del perfil"}
        else:
            attenuation["default_value"] = value
    return surface, rows, warnings, attenuation


def _default_warnings(defaults: dict, usage: dict) -> list[str]:
    return [f"{default_factors.NAMES[name]}: se usa el factor por defecto {default_factors.number(defaults[name])} en todos "
            f"los eventos ({usage[name]['reason']})." for name in default_factors.NAMES
            if name in usage and usage[name]["mode"] != "fallback"]


def _calibration_factor(cal: dict, defaults: dict, usage: dict) -> dict:
    manual = defaults.get("cf")
    if manual is None:
        return _cf_factor(cal["cf"])
    reason, factor = None, None
    if defaults["always"]:
        reason = "el perfil pide usar siempre los factores por defecto"
    elif "cf" not in cal:
        reason = "el perfil no da el factor de calibración"
    else:
        try:
            factor = _cf_factor(cal["cf"])
        except (InputError, KeyError) as exc:
            reason = _describe(exc)
    usage["cf"] = {"mode": "always" if defaults["always"] else "missing" if reason else "fallback", "reason": reason}
    if factor is not None:
        return {**factor, "fallback_value": manual}
    return {"value": manual, "provenance": "factor por defecto del perfil", "identifier": "DEFAULT-FACTOR-CF",
            "relative_standard_uncertainty": None}


def to_internal(data: dict, base_directory: Path = Path(".")) -> dict:
    """Engine configuration for a simplified profile."""
    profile = load_profile(data)
    _check_fields(profile)
    try:
        return _to_internal(profile, data, Path(base_directory))
    except KeyError as exc:
        campo = str(exc.args[0]) if exc.args else "?"
        bloque = next((b for b in BLOCKS if campo in FIELDS[b] or campo == b), None)
        nombre = f"{bloque}.{campo}" if bloque and bloque != campo else campo
        raise InputError(f"Perfil: falta el campo {nombre}. Cada perfil es completo e independiente "
                         "(véase equipos/plantilla_equipo.json).") from None


def _to_internal(profile: dict, data: dict, base_directory: Path) -> dict:
    defaults, usage, characterization = default_factors.read(profile.get("default_factors")), {}, {}
    dev, geo, beam = profile["device"], profile["geometry"], profile["beam"]
    cal, pat, dos = profile.get("calibration", {}), profile.get("patient", {}), profile["dosimetry"]
    tab = _table_internal(profile["table"])
    tracked = {"geometry": ("source_to_isocenter_mm", "reference_point_from_isocenter_mm"),
               "beam": ("anode_angle_deg", "fixed_filtration_mm_al", "al_with_cu_filter_mm"),
               "calibration": ("cf",),
               "table": ("readings_to_motion", "reference"),
               "patient": ("shoulders_from_head_edge_mm",)}
    assumed = [f"{block}.{key}" for block, keys in tracked.items() for key in keys
               if key in profile.get(block, {}) and _source(profile[block][key]) is None]
    cf = _calibration_factor(cal, defaults, usage)
    if usage.get("cf", {}).get("mode") in ("always", "missing") and "calibration.cf" not in assumed:
        assumed.append("calibration.cf")
    assumed += _table_assumed(profile["table"])
    if "reference" not in profile["table"]:
        assumed.append("table.reference (ausente: se estima)")

    # Las distancias se leen de cada evento del RDSR (DCM 113748, 113750, 113737). En el perfil son opcionales:
    # solo hacen falta si los RDSR del equipo no las traen.
    sod = _positive(geo["source_to_isocenter_mm"], "geometry.source_to_isocenter_mm") if "source_to_isocenter_mm" in geo else None
    ref = float(_value(geo["reference_point_from_isocenter_mm"]))
    if ref < 0 or (sod is not None and ref >= sod):
        raise InputError("Perfil: reference_point_from_isocenter_mm debe estar entre 0 y la distancia foco–isocentro.")
    sid = _positive(geo["source_to_detector_mm"], "geometry.source_to_detector_mm") if "source_to_detector_mm" in geo else None
    if sid is not None and sod is not None and sid <= sod:
        raise InputError("Perfil: la distancia foco–detector debe superar la foco–isocentro.")
    if geo["field_size_at"] not in ("detector", "isocenter"):
        raise InputError("Perfil: geometry.field_size_at debe ser 'detector' o 'isocenter'.")
    if geo["collimation"] not in ("rectangular", "circular"):
        raise InputError("Perfil: geometry.collimation debe ser 'rectangular' o 'circular'.")
    signs = geo["angle_signs"]
    if not (isinstance(signs, list) and len(signs) == 2 and all(s in (1, -1) for s in signs)):
        raise InputError("Perfil: geometry.angle_signs debe ser [±1, ±1].")

    size = [_positive(v, "table.size_mm") for v in _value(tab["size_mm"])]
    if len(size) != 3:
        raise InputError("Perfil: table.size_mm debe ser [largo, ancho, espesor].")
    mattress_free = _mattress_free(tab)
    table = {
        "id": f"{dev.get('name', 'equipo')}-mesa", "name": f"Mesa de {dev.get('name', 'equipo')}",
        "source": "perfil de equipo (formato simplificado)",
        "length_mm": size[0], "width_mm": size[1], "thickness_mm": size[2],
        "positive_primary_detector": "left" if signs[0] == 1 else "right",
        "positive_secondary_detector": "cranial" if signs[1] == 1 else "caudal",
        "motion_matrix_i_per_mm": _value(tab["readings_to_motion"]),
        "motion_note": _source(tab["readings_to_motion"]) or "Supuesta: no se ha comprobado con desplazamientos conocidos.",
        "radimetrics": {"other_readings_mm": {
            k: float(_value(v)) for k, v in (("anchura_del_colchon", mattress_free),
                                             ("shoulder_to_head", pat.get("shoulders_from_head_edge_mm")))
            if v is not None}},
    }
    if tab.get("reference"):
        r = tab["reference"]
        table["reference"] = {"readings_long_lat_height_mm": [float(x) for x in _value(r["readings_mm"])],
                              "marker_table_mm": [float(x) for x in _value(r["isocenter_on_table_mm"])],
                              "marker_isocenter_mm": [0., 0., 0.],
                              "status": "measured_profile_reference",
                              "provenance": _source(r) or "perfil de equipo"}

    kernel = dos.get("scatter_kernel", False)
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    surface, hvl_rows, hvl_warnings, attenuation = _factor_specifications(
        profile, tab, table, with_cu, mattress_free, Path(base_directory), characterization, defaults, usage)
    if "table_transmission" in usage and usage["table_transmission"]["mode"] != "fallback" \
            and "table.transmission" not in assumed:
        assumed.append("table.transmission")
    if "backscatter" in usage and usage["backscatter"]["mode"] != "fallback":
        assumed.append("dosimetry.surface_factors")

    posture = pat.get("posture")
    if "posture" in pat and posture not in POSTURES:
        raise InputError(f"Perfil: patient.posture debe ser uno de {list(POSTURES)}.")
    characterized = [k for k in ("calibration.cf", "table.transmission", "table.reference")
                     if not any(a == k or a.startswith(k + ".") or (k == "table.transmission" and
                                a.startswith(("table.tabletop", "table.mattress"))) for a in assumed)
                     and (k != "table.reference" or tab.get("reference"))]
    return {
        "version": f"profile:{dev.get('name', 'equipo')}",
        "manufacturer": dev.get("manufacturer", "generic"), "model": dev.get("model", "generic"),
        "validation_status": "research_profile_" + ("characterized" if len(characterized) == 3 else "partially_assumed"),
        "dose_medium": "water",
        "geometry": {"table_calibration": table, "source_to_isocenter_mm": sod, "source_to_detector_mm": sid,
                     "source_to_irp_mm": sod - ref if sod is not None else None, "field_reference": geo["field_size_at"],
                     "collimation_shape": geo["collimation"], "rotation_order": "primary_then_secondary",
                     "isocenter_mm": [0, 0, 0], "table_coordinates": "legacy"},
        "factors": {"cf": cf},
        "table_attenuation": attenuation,
        "surface_factors": surface,
        **({"scatter_kernel": kernel} if kernel not in (None, False) else {}),
        "rdsr_relative_standard_uncertainty": None, "allow_uniform_sweep": False,
        "research_policy": {"allow_research_assumptions": True,
                            "notes": "Comportamiento genérico de investigación: recupera distancias de eventos vecinos."},
        "_profile": {"format": "dermadose-profile-1", "device": dev, "assumed_fields": assumed,
                     **({"default_posture": POSTURES[posture]} if posture is not None else {}),
                     "hvl_check": hvl_rows,
                     "beam_characterization": characterization,
                     **({"default_factors": {**defaults, "usage": usage}} if usage else {}),
                     "warnings": hvl_warnings + _default_warnings(defaults, usage) + ([f"Datos supuestos (sin 'source'): {', '.join(assumed)}."]
                                                 if assumed else [])},
    }


def characterize_profile(path: Path, *, output: Path | None = None, tables: Path | None = None) -> dict:
    """``--caracterizar``: fit the fixed aluminium, build the tables and write a copy of the profile.

    The copy declares the fitted aluminium with its origin, so later runs do not
    fit again. With ``tables`` the tables are also copied next to the profile and
    declared in beam.spectral_dataset, to carry them to computers without SpekPy.
    """
    import shutil
    from dermadose.haz.beam_characterization import ensure_dataset, fit_fixed_filtration
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not is_simple_profile(data):
        raise InputError("--caracterizar necesita un perfil en el formato simplificado.")
    profile = load_profile(data)
    beam = profile["beam"]
    if not beam.get("hvl_measured"):
        raise InputError("--caracterizar necesita beam.hvl_measured (CHR medidas).")
    if "anode_angle_deg" not in profile.get("beam", {}):
        raise InputError("--caracterizar necesita beam.anode_angle_deg (placa del tubo o manual de servicio). "
                         "Sin él, el programa usa los factores de Benmakhlouf y estima el Al fijo con sus CHR.")
    angle = float(_value(beam["anode_angle_deg"]))
    with_cu = float(_value(beam.get("al_with_cu_filter_mm", 0.)))
    fit = fit_fixed_filtration(beam["hvl_measured"], angle, with_cu)
    declared = data.get("beam", {}).get("fixed_filtration_mm_al")
    record = {"origin": "ajustado a las CHR medidas", **fit}
    directory = ensure_dataset(angle, fit["fixed_filtration_mm_al"], with_cu, characterization=record)
    out = deepcopy(data)
    beam_out = out.setdefault("beam", {})
    n = len(fit["fit_voltages_kvp"])
    beam_out["fixed_filtration_mm_al"] = {
        "value": fit["fixed_filtration_mm_al"],
        "source": f"ajustado con --caracterizar a las CHR sin Cu a {n} tensiones (SpekPy {fit['spekpy_version']}, "
                  f"ánodo de {angle:g}°, RMS {100*fit['rms_fit_relative']:.1f} %)"}
    out.setdefault("dosimetry", {})["surface_factors"] = "spectral"
    output = Path(output) if output else path.with_name(path.stem + "_caracterizado.json")
    if tables:
        tables = Path(tables)
        if tables.exists():
            raise InputError(f"La carpeta de tablas ya existe: {tables}; elija una nueva.")
        shutil.copytree(directory, tables)
        beam_out["spectral_dataset"] = os.path.relpath(tables.resolve(), output.resolve().parent)
    output.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"fit": fit, "declared_before": _value(declared), "tables": str(tables or directory), "output": str(output)}


def main(argv=None) -> int:
    """Show the engine configuration and the checks for a simplified profile."""
    import argparse
    parser = argparse.ArgumentParser(description="Comprueba un perfil de equipo y muestra la configuración interna.")
    parser.add_argument("perfil", type=Path)
    parser.add_argument("--interno", action="store_true", help="Imprimir la configuración interna completa")
    parser.add_argument("--caracterizar", action="store_true",
                        help="Ajustar el Al fijo a las CHR medidas, generar las tablas de B y f y escribir una copia del perfil")
    parser.add_argument("--salida", type=Path, help="Perfil caracterizado (por defecto PERFIL_caracterizado.json)")
    parser.add_argument("--tablas", type=Path, help="Copiar también las tablas a esta carpeta nueva y declararlas en el perfil")
    args = parser.parse_args(argv)
    if args.caracterizar:
        try:
            result = characterize_profile(args.perfil, output=args.salida, tables=args.tablas)
        except InputError as exc:
            print(f"ERROR: {exc}")
            return 2
        fit = result["fit"]
        print(f"Ánodo de {fit['anode_angle_deg']:g}° · Al fijo ajustado: {fit['fixed_filtration_mm_al']:.3f} mm "
              f"(RMS del ajuste {100*fit['rms_fit_relative']:.2f} %; SpekPy {fit['spekpy_version']})")
        if result["declared_before"] is not None:
            print(f"  El perfil declaraba {float(result['declared_before']):g} mm; la copia usa el valor ajustado.")
        for row in fit["hvl"]:
            print(f"  CHR {row['kvp']:g} kV, {row['cu_mm']:g} mm Cu ({row['role']}): medida {row['measured_mm_al']:g}, "
                  f"modelo {row['model_mm_al']:.3f} mm Al, {100*row['relative_difference']:+.1f} %")
        for w in fit["warnings"]:
            print("  AVISO:", w)
        print(f"  Tablas: {result['tables']}")
        print(f"  Perfil caracterizado: {result['output']}")
        return 0
    data = json.loads(args.perfil.read_text(encoding="utf-8-sig"))
    if not is_simple_profile(data):
        print("El fichero ya está en el formato interno; no hay nada que traducir.")
        return 0
    internal = to_internal(data, args.perfil.parent)
    report = internal["_profile"]
    print(f"Perfil {report['device'].get('name', '')}: {internal['validation_status']}")
    beam = report["beam_characterization"]
    if "anode_angle_deg" in beam:
        print(f"  Haz: ánodo de {beam['anode_angle_deg']} ({beam['anode_angle_source']}), "
              f"Al fijo {beam.get('fixed_filtration_mm_al')} mm ({beam.get('origin')}); "
              f"tablas {beam['surface_factors']}: {beam['tables']}")
    else:
        print("  Haz: sin caracterizar; retrodispersión y conversión aire–agua por defecto")
    for row in report["hvl_check"]:
        print(f"  CHR {row['kvp']:g} kV, {row['cu_mm']:g} mm Cu: medida {row['measured_mm_al']:g}, "
              f"modelo {row['model_mm_al']}, diferencia {row['relative_difference']}")
    for w in report["warnings"]:
        print("  AVISO:", w)
    if args.interno:
        print(json.dumps(internal, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
