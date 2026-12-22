"""Cálculo por evento y suma sobre coordenadas de paciente invariables."""
from __future__ import annotations

from dataclasses import dataclass, replace
from copy import deepcopy
from collections.abc import Sequence
import math
import time
from collections import OrderedDict

import numpy as np
from pathlib import Path

from dermadose.entrada.config import Equipment
from dermadose.domain import InputError, IrradiationEvent
from dermadose.geometria.geometry import event_slices, project, beam_view, geometry_preflight, Projection
from dermadose.entrada.irp import verify_irp
from dermadose.entrada.missing_data import FIELD_QUALITY, field_from_kap, fill_srp, assumptions as missing_data_assumptions
from dermadose.geometria.patient import SkinSurface, sample_patient
from dermadose.calculo.metrics import neighbourhood_psd, dose_area_summary, surface_metrics
from dermadose.geometria.mesh_processing import mesh_quality


class EventMaps(Sequence):
    """Per-event maps stored sparsely; each item is returned as a dense array.

    Memory grows with the irradiated faces of each event, not with
    events x surface samples. Values are stored exactly (float64).
    """

    def __init__(self, size: int):
        self.size = int(size)
        self._indices: list[np.ndarray] = []
        self._values: list[np.ndarray] = []

    def append(self, dense: np.ndarray) -> None:
        dense = np.asarray(dense, dtype=float)
        if dense.shape != (self.size,):
            raise ValueError("Mapa de evento con tamaño incompatible.")
        index = np.flatnonzero(dense)
        dtype = np.int32 if self.size < 2**31 else np.int64
        self._indices.append(index.astype(dtype))
        self._values.append(dense[index].copy())

    def __len__(self) -> int:
        return len(self._indices)

    def __getitem__(self, item):
        if isinstance(item, slice):
            return [self[i] for i in range(*item.indices(len(self)))]
        dense = np.zeros(self.size)
        dense[self._indices[item]] = self._values[item]
        return dense

    def __iter__(self):
        for i in range(len(self)):
            yield self[i]

    def __array__(self, dtype=None, copy=None):
        stacked = np.zeros((len(self), self.size))
        for i, (index, values) in enumerate(zip(self._indices, self._values)):
            stacked[i, index] = values
        return stacked if dtype is None else stacked.astype(dtype)

    def value_at(self, item: int, sample: int) -> float:
        """Dose of one event at one surface sample, without densifying."""
        index = self._indices[item]
        position = np.searchsorted(index, sample)
        return float(self._values[item][position]) if position < len(index) and index[position] == sample else 0.

    def nonzero(self, item: int) -> tuple[np.ndarray, np.ndarray]:
        return self._indices[item], self._values[item]


@dataclass
class Calculation:
    surface: SkinSurface
    total_gy: np.ndarray
    event_maps_gy: EventMaps
    summary: dict


# Upper bound for cached projections of repeated beam geometries. Each entry
# holds per-sample arrays (~74 bytes per surface sample).
GEOMETRY_CACHE_BYTES = 256 * 2**20


def _texto_huecos(events):
    from dermadose.entrada.huecos import resumen, texto_resumen
    return texto_resumen(resumen(events))


def _table_angle_warnings(events):
    from dermadose.entrada.rdsr import table_angle_warnings
    return table_angle_warnings(events)


def _projection_bytes(geo: Projection) -> int:
    return int(sum(getattr(geo, name).nbytes for name in (
        "visible_mask", "distance_mm", "table_intersection_mask", "table_angle_deg", "field_area_cm2",
        "room_points_mm", "skin_angle_deg", "field_fraction_xy")))


def _maximum_names(stage: str) -> dict:
    """Explicit physical names for the legacy psd_point_gy (memoria, sección 2.4.1)."""
    if stage == "skin_dose":
        return {"max_modeled_surface_dose_gy": None}
    return {"max_air_kerma_gy": None}


def _factor_metadata(equipment: Equipment) -> dict:
    def describe(factor) -> dict:
        data = {
            "identifier": factor.identifier,
            "provenance": factor.provenance,
            "relative_standard_uncertainty": factor.relative_standard_uncertainty,
            "representation": "constant" if factor.value is not None else "tabulated_interpolated",
        }
        if factor.value is not None:
            data["value"] = factor.value
        if factor.axes is not None:
            data["axes"] = {name: {"minimum": float(min(values)), "maximum": float(max(values)),
                                   "points": [float(v) for v in values]}
                            for name, values in factor.axes.items()}
        return data
    metadata = {name: describe(factor) for name, factor in equipment.factors.items()}
    by_mode = {}
    for mode, factors in equipment.factors_by_mode.items():
        by_mode[mode] = {name: describe(factor) for name, factor in factors.items()}
    return {"default": metadata, "by_mode": by_mode}


def normalize(ev: IrradiationEvent, equipment: Equipment) -> IrradiationEvent:
    """Only explicitly versioned device geometry may fill missing distances."""
    g = equipment.geometry_for(ev.plane)
    updates = {}
    q = ev.quality.copy()
    for field, cfg in (("sid_mm", "source_to_detector_mm"), ("sod_mm", "source_to_isocenter_mm"),
                       ("srp_mm", "source_to_irp_mm")):
        if getattr(ev, field) is None:
            if g.get(cfg) is None:
                raise InputError(f"El evento {ev.uid} del RDSR no trae la distancia {field[:-3].upper()} "
                                 f"y el perfil no la da: añade geometry.{cfg.replace('irp', 'isocenter')} al perfil del equipo.")
            updates[field] = float(g[cfg])
            q[field] = "defaulted_from_equipment_configuration"
    if ev.field_shape is None:
        shape = g.get("collimation_shape", "rectangular")
        if shape not in ("rectangular", "circular"):
            raise InputError(f"geometry.collimation_shape {shape!r}: use rectangular o circular.")
        updates["field_shape"] = shape
        q["field_shape"] = "from_equipment_configuration" if "collimation_shape" in g else "default_rectangular"
    else:
        shape = ev.field_shape
    area = ev.original.get("collimated_field_area_m2")
    if shape == "circular" and area is not None and q.get("field_size") == "square_equivalent_from_collimated_field_area":
        diameter = math.sqrt(4*float(area)/math.pi)*1000.
        updates["field_width_mm"] = updates["field_height_mm"] = diameter
        q["field_size"] = "circle_diameter_from_collimated_field_area"
    reference = ev.field_reference or g["field_reference"]
    distance = updates.get("sid_mm", ev.sid_mm) if reference == "detector" else updates.get("sod_mm", ev.sod_mm)
    estimated = field_from_kap(ev, shape, distance, updates.get("srp_mm", ev.srp_mm))
    if estimated is not None:
        size, audit = estimated
        updates["field_width_mm"] = updates["field_height_mm"] = size
        updates["original"] = {**ev.original, "field_from_kap": audit}
        q["field_size"] = FIELD_QUALITY
    system = g["table_coordinates"]
    if ev.table_system != system:
        keys = ("table_x_iso", "table_y_iso", "table_z_iso") if system == "isocenter" else (
            "table_lat", "table_long", "table_height")
        raw = ev.original
        if all(k in raw for k in keys):
            updates["table_mm"] = tuple(raw[k][0]["value"] for k in keys)
            updates["table_system"] = system
            q["table_mm"] = f"selected_{system}_from_rdsr"
        elif equipment.registered_frames is not None:
            raise InputError(f"Evento {ev.uid}: el registro requiere las tres lecturas originales DCM 113751–113753.")
        elif ev.table_system == "isocenter" and system == "legacy" and ev.table_mm is not None:
            # Isocenter positions are offsets, whereas legacy positions use the
            # configured table zero. Keep the axes chosen in this JSON; do not
            # apply a second zero subtraction to isocenter-relative data.
            position = np.asarray(ev.table_mm, dtype=float)
            matrix = np.asarray(g["table_matrix"], dtype=float)
            origin = np.asarray(g["table_origin_mm"], dtype=float)
            isocenter = np.asarray(g.get("isocenter_mm", [0., 0., 0.]), dtype=float)
            source_matrix = np.asarray(g.get("isocenter_table_matrix", g["table_matrix"]), dtype=float)
            if (position.shape != (3,) or source_matrix.shape != (3, 3)
                    or not np.all(np.isfinite(source_matrix)) or not np.all(np.isfinite(position))
                    or not np.allclose(source_matrix.T @ source_matrix, np.eye(3), atol=1e-7)):
                raise InputError("Coordenadas de mesa respecto al isocentro inválidas.")
            room_position = isocenter + source_matrix @ position
            try:
                converted = origin + np.linalg.solve(matrix, room_position)
            except np.linalg.LinAlgError as exc:
                raise InputError("table_matrix no permite transformar las coordenadas de mesa.") from exc
            updates["table_mm"] = tuple(converted.tolist())
            updates["table_system"] = system
            updates["original"] = {**updates.get("original", ev.original), "table_coordinate_conversion": {
                "source_system": "isocenter", "source_mm": position.tolist(),
                "target_system": system, "target_mm": converted.tolist(),
                "room_position_mm": room_position.tolist(),
                "axes_source": "isocenter_table_matrix" if "isocenter_table_matrix" in g else "selected_configuration_table_matrix"}}
            q["table_mm"] = "converted_isocenter_to_configured_table_reference"
    updates["quality"] = q
    return replace(ev, **updates)


def _collimation_assumption(events) -> str:
    shapes = {ev.field_shape or "rectangular" for ev in events}
    sources = {ev.quality.get("field_shape", "default_rectangular") for ev in events}
    names = {"rectangular": "rectangular", "circular": "circular (elipse si los lados difieren)"}
    text = "Colimación " + " y ".join(names[s] for s in sorted(shapes))
    if sources == {"default_rectangular"}:
        text += " (supuesta: ni el RDSR ni el perfil declaran la forma)"
    elif any(s.startswith("from_rdsr") for s in sources):
        text += " (del RDSR en algún evento)"
    else:
        text += " (del perfil del equipo)"
    return text


def _factor(factors: dict, name: str, context: dict, defaults: dict | None = None) -> np.ndarray:
    """Factor ``name``; en ``defaults`` se anota si alguno de sus puntos tomó el factor por defecto."""
    values, reason = factors[name].evaluate_or_default(**context)
    if defaults is not None:
        key = {"table_total": "table_transmission"}.get(name, name)
        if reason is not None:
            defaults[key] = {"value": factors[name].fallback, "reason": reason}
        elif factors[name].identifier.startswith("DEFAULT-FACTOR"):
            defaults[key] = {"value": factors[name].value, "reason": "en todos los eventos"}
    return values


def _dose(ev: IrradiationEvent, equipment: Equipment, surface: SkinSurface,
          stage: str, geo: Projection | None = None, scatter_cache: dict | None = None) -> tuple[np.ndarray, dict]:
    geo = project(ev, equipment, surface) if geo is None else geo
    kernel = equipment.scatter_kernel if stage == "skin_dose" else None
    scatter_cache = {} if scatter_cache is None else scatter_cache
    scatter_audit = None
    count = len(surface.points_mm)
    dose = np.zeros(count)
    if not np.any(geo.visible_mask):
        return dose, {"irradiated_cells": 0, "table_cells": 0, "maximum_gy": 0., "maximum_location_mm": None}
    mask = geo.visible_mask
    distance = geo.distance_mm[mask]
    components: dict[str, np.ndarray] = {}
    surface_factor_audit = None
    kerma = float(ev.ka_r_gy) * (geo.beam.irp_distance_mm/distance)**2
    components["inverse_square"] = (geo.beam.irp_distance_mm/distance)**2
    correction = np.ones(len(distance))
    defaults: dict[str, dict] = {}   # factores por defecto del perfil usados en este evento
    if stage != "free_air":
        factors = equipment.factors_for(ev)
        context = {"kvp": ev.kvp, "filtration_mm_cu": ev.filtration_mm_cu,
                   "field_area_cm2": geo.field_area_cm2[mask],
                   "table_angle_deg": geo.table_angle_deg[mask],
                   "skin_angle_deg": geo.skin_angle_deg[mask],
                   "field_fraction_x": np.clip(geo.field_fraction_xy[mask, 0], -1., 1.),
                   "field_fraction_y": np.clip(geo.field_fraction_xy[mask, 1], -1., 1.),
                   "patient_thickness_mm": equipment.patient.get("thickness_mm",
                       2*float(equipment.patient.get("semi_axis_z_mm", 0.)))}
        cf = _factor(factors, "cf", context, defaults)
        correction *= cf
        components["cf"] = cf
        # Optional measured profile, relative to central-axis kerma; never a
        # guessed heel correction. See TG357 and Gañán Mora et al. (2024).
        if "beam_profile" in factors:
            profile = _factor(factors, "beam_profile", context)
            correction *= profile
            components["beam_profile"] = profile
        table = geo.table_intersection_mask[mask]
        if np.any(table):
            table_context = {key: value[table] if isinstance(value, np.ndarray) else value
                             for key, value in context.items()}
            try:
                if "table_total" in factors:
                    transmission = _factor(factors, "table_total", table_context, defaults)
                else:
                    transmission = _factor(factors, "table_normal", table_context)*_factor(
                        factors, "table_angular", table_context)
            except InputError as exc:
                raise InputError(f"Evento {ev.uid}: transmisión de mesa: {exc}") from exc
            correction[table] *= transmission
            components["table_transmission"] = transmission
        if stage == "skin_dose":
            if equipment.surface_factor_provider is not None:
                pair = equipment.surface_factor_provider.evaluate_event(ev, geo.field_area_cm2[mask])
                bsf, fskin = pair.k_bs, pair.k_f
                surface_factor_audit = pair.audit
                manual = pair.audit.get("default_factors")
                if manual:
                    defaults["backscatter"] = {"value": manual["k_bs"], "reason": manual["reason"]}
                    defaults["water_air"] = {"value": manual["k_f"], "reason": manual["reason"]}
                    # Un B constante no dice cómo cambia con el campo: sin una longitud declarada
                    # no hay con qué calibrar el núcleo y el evento se calcula sin él.
                    if kernel is not None and kernel.length_cm is None:
                        kernel = None
                        defaults["backscatter"]["kernel_off"] = True
                components["k_BS"] = bsf
                components["k_f"] = fskin
            else:
                bsf = _factor(factors, "bsf", context)
                fskin = _factor(factors, "f_skin", context)
            components["bsf"] = bsf
            components["f_skin"] = fskin
            if kernel is not None:
                # Tables give the amount (k_BS) and k_f; the kernel only places
                # the backscatter: k_f·(P + S) instead of k_f·k_BS·P.
                scatter_audit = _kernel_dose(ev, equipment, surface, geo, factors, context,
                                             kerma*correction, fskin, kernel, scatter_cache)
                dose = scatter_audit.pop("dose")
                components["scatter_over_primary"] = scatter_audit.pop("scatter_over_primary")
            else:
                correction *= bsf*fskin
    if scatter_audit is None:
        dose[mask] = kerma * correction
    idx = int(np.argmax(dose))
    at_maximum = _factors_at(idx, mask, distance, components, geo)
    return dose, {
        "irradiated_cells": int(np.sum(mask)),
        "irradiated_area_cm2": float(np.sum(surface.area_mm2[mask])/100.),
        "table_cells": int(np.sum(geo.table_intersection_mask)),
        "maximum_gy": float(dose[idx]),
        "maximum_location_mm": surface.points_mm[idx].tolist(),
        "surface_factor_audit": surface_factor_audit,
        "scatter_kernel": scatter_audit,
        "component_ranges": {name: [float(np.min(values)), float(np.max(values))]
                             for name, values in components.items()},
        "at_maximum": at_maximum,
        "default_factors": defaults,
    }


_HVL_TABLES: dict = {}


def _model_hvl(ev: IrradiationEvent, equipment: Equipment) -> float | None:
    """First HVL (mm Al) of the event beam in the model DermaDose uses (kVp, profile Al, event Cu).

    It is the HVL of the spectra behind the backscatter and table factors, not a
    measurement; None when the profile has no HVL data set or the beam is out of it.
    """
    from dermadose.haz.table_attenuation import hvl_table, hvl_dataset_directory
    import json as _json
    from dermadose.haz.surface_factors import beam_specification
    sf = beam_specification(equipment.raw.get("surface_factors"))
    try:
        key = (_json.dumps(sf.get("hvl_measured"), sort_keys=True) if sf.get("provider") == "benmakhlouf_2011_hvl"
               else str(hvl_dataset_directory(sf, Path("."))))
        table = _HVL_TABLES.get(key)
        if table is None:
            table = _HVL_TABLES[key] = hvl_table(sf, Path("."))
        cu = float(ev.filtration_mm_cu or 0.)
        with_cu = float((equipment.raw.get("_table_attenuation") or {}).get("al_with_cu_mm", 0.) or 0.)
        al = float(sf["inherent_al_mm"]) + (with_cu if cu > 0 else 0.)
        return float(table.at(float(ev.kvp), cu, al))
    except Exception:
        return None


def _event_parameters(ev: IrradiationEvent, equipment: Equipment) -> dict:
    """RDSR inputs as the engine used them, and the isocentre on the tabletop."""
    from dermadose.geometria.placement import rdsr_readings
    readings = None
    try:
        r = rdsr_readings(ev)
        readings = None if r is None else [float(x) for x in r]
    except Exception:
        readings = None
    iso = None
    frames = equipment.registered_frames
    if frames is not None:
        try:
            t = np.asarray(frames.table_origin_i(ev), dtype=float)  # table origin in I (left, down, head)
            iso = {"left_mm": float(-t[0]), "from_head_edge_mm": float(t[2]), "above_tabletop_mm": float(t[1])}
        except Exception:
            iso = None
    original = ev.original or {}
    scaled = original.get("field_scaled_to_kap")
    return {"timestamp": ev.timestamp, "mode": ev.mode, "kvp": ev.kvp, "filtration_mm_cu": ev.filtration_mm_cu,
            "hvl_mm_al": _model_hvl(ev, equipment),
            "primary_deg": ev.primary_deg, "secondary_deg": ev.secondary_deg,
            "sid_mm": ev.sid_mm, "sod_mm": ev.sod_mm, "srp_mm": ev.srp_mm,
            "table_readings_mm": {"longitudinal": readings[0], "lateral": readings[1], "height": readings[2]}
            if readings is not None and len(readings) == 3 else None,
            "isocenter_on_tabletop": iso,
            "field_width_mm": ev.field_width_mm, "field_height_mm": ev.field_height_mm,
            "field_size_source": ev.quality.get("field_size"), "field_scaled_to_kap": scaled}


def _factors_at(idx: int, mask: np.ndarray, distance: np.ndarray, components: dict, geo: Projection) -> dict | None:
    """Factors applied at one skin cell (the event maximum), for the per-event table.

    Components are stored over the irradiated cells; the table transmission only
    over those whose ray crosses the tabletop (1 elsewhere).
    """
    if not mask[idx]:
        return None
    k = int(np.count_nonzero(mask[:idx]))
    table = geo.table_intersection_mask[mask]

    def value(name):
        values = components.get(name)
        if values is None:
            return None
        values = np.asarray(values, dtype=float)
        return float(values) if values.ndim == 0 else float(values[min(k, len(values)-1)])

    crossed = bool(table[k])
    transmission = 1.
    if crossed and "table_transmission" in components:
        t = np.asarray(components["table_transmission"], dtype=float)
        transmission = float(t) if t.ndim == 0 else float(t[int(np.count_nonzero(table[:k]))])
    return {"cf": value("cf"), "table_crossed": crossed, "table_transmission": transmission,
            "bsf": value("bsf"), "f_skin": value("f_skin"), "inverse_square": value("inverse_square"),
            "beam_profile": value("beam_profile"), "source_to_skin_mm": float(distance[k]),
            "field_area_at_skin_cm2": float(geo.field_area_cm2[idx])}


def _kernel_dose(ev, equipment, surface, geo, factors, context, primary_in_field, fskin, kernel, cache) -> dict:
    """Dose with the backscatter kernel; see docs/dispersion_fuera_campo.md."""
    from dermadose.haz.scatter_kernel import receivers, scatter
    mask = geo.visible_mask
    calibration = cache.setdefault("calibration", None)
    if calibration is None:
        from dermadose.haz.scatter_kernel import Calibration
        calibration = cache["calibration"] = Calibration(kernel)
    fit = calibration.length_for(ev, equipment, factors)
    # Reference field: the event's field at the median depth of the irradiated skin.
    reference_area = float(np.median(geo.field_area_cm2[mask]))
    if equipment.surface_factor_provider is not None:
        pair = equipment.surface_factor_provider.evaluate_event(ev, reference_area)
        k_bs_reference, k_f_reference = float(pair.k_bs), float(pair.k_f)
    else:
        scalar = {key: (np.median(value) if isinstance(value, np.ndarray) else value) for key, value in context.items()}
        scalar["field_area_cm2"] = reference_area
        k_bs_reference = float(_factor(factors, "bsf", scalar))
        k_f_reference = float(_factor(factors, "f_skin", scalar))
    key = cache.get("geometry_key")
    receiver_cache = cache.setdefault("receivers", {})
    if len(receiver_cache) > 512:  # bounded like the projection cache
        receiver_cache.clear()
    if key is None or key not in receiver_cache:
        ids = receivers(ev, equipment, surface, geo, kernel.margin_mm)
        if key is not None:
            receiver_cache[key] = ids
    else:
        ids = receiver_cache[key]
    primary = np.zeros(len(surface.points_mm))
    primary[mask] = primary_in_field
    scattered, audit = scatter(ev, equipment, surface, geo, primary, k_bs_reference, fit["length_cm"], kernel, ids)
    dose = scattered*k_f_reference
    dose[mask] += primary_in_field*np.asarray(fskin)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = scattered[mask]/primary_in_field
    return {**audit, "dose": dose, "scatter_over_primary": np.where(np.isfinite(ratio), ratio, 0.),
            "k_f_reference": k_f_reference, "reference_field_area_cm2": reference_area,
            "length_fit": {k: v for k, v in fit.items() if k not in ("sides_cm", "k_bs")}}


KERNEL_ASSUMPTION = ("Retrodispersión repartida con un núcleo exp(−r/λ)/r calibrado con las tablas k_BS activas: "
                     "distancias en el plano perpendicular al haz, agua semiinfinita, receptores visibles desde el foco "
                     "dentro del margen; forma no verificada con Monte Carlo ni película")


def _kernel_summary(equipment: Equipment, stage: str, reports: list) -> dict | None:
    """Kernel settings and the fitted λ of every event (docs/dispersion_fuera_campo.md)."""
    settings = equipment.scatter_kernel
    if stage != "skin_dose" or settings is None:
        return None
    samples = [sample for report in reports for sample in (report.get("scatter_kernel_per_sample") or []) if sample]
    lengths = [sample["length_cm"] for sample in samples]
    residuals = [sample["length_fit"].get("max_relative_residual") for sample in samples]
    residuals = [r for r in residuals if r is not None]
    return {**settings.describe(),
            "formalism": "D = k_f·(P + S); S = a·(P ⊛ exp(−r/λ)/(2πλr)); a fixes the field-centre value to the k_BS table",
            "length_cm_range": [min(lengths), max(lengths)] if lengths else None,
            "max_fit_relative_residual": max(residuals) if residuals else None,
            "scatter_only_cells_max_per_sample": max((s["scatter_only_cells"] for s in samples), default=0)}


def uncertainty(equipment: Equipment, stage: str, events: Sequence[IrradiationEvent]) -> dict:
    names = [] if stage == "free_air" else ["cf"] + sorted({
        name for ev in events for name in equipment.factors_for(ev)
        if name in ("table_total", "table_normal", "table_angular", "beam_profile")})
    known: dict[str, float] = {}
    missing = ["posición real del paciente", "geometría real del campo", "incertidumbre de discretización"]
    if stage == "skin_dose":
        if equipment.surface_factor_provider is not None:
            # bsf/f_skin do not exist with the tabulated provider; name the real component.
            missing.append("incertidumbre de factores superficiales tabulados (k_BS·k_f) y de su interpolación")
        else:
            names += ["bsf", "f_skin"]
        if equipment.scatter_kernel is not None:
            missing.append("forma del núcleo de retrodispersión (bordes y fuera del campo) sin verificación independiente")
    for name in names:
        uncertainties = [equipment.factors_for(ev)[name].relative_standard_uncertainty
                         for ev in events if name in equipment.factors_for(ev)]
        if not uncertainties or any(u is None for u in uncertainties):
            missing.append(f"incertidumbre de {name}")
        else:
            known[name] = max(uncertainties)
    u_kar = equipment.raw.get("rdsr_relative_standard_uncertainty")
    if u_kar is None:
        missing.append("incertidumbre de Ka,r informado")
    else:
        known["ka_r"] = float(u_kar)
    return {"partial_relative_standard_uncertainty": math.sqrt(sum(x*x for x in known.values())),
            "quantified_components": known, "unquantified_components": missing,
            "complete_budget": False,
            "aggregation_assumption": "quadrature of configured component maxima; zero covariance assumed, not propagated PSD uncertainty"}


def calculate(events: Sequence[IrradiationEvent], equipment: Equipment, stage: str = "free_air", *,
              surface: SkinSurface | None = None, detailed: bool = True,
              cache_geometry: bool = True, progress_callback=None, diagnostic_callback=None) -> Calculation:
    """Evaluate a fixed surface. Reuse `surface` only for unchanged local anatomy.

    Bounded, call-local cache cannot leak geometry between configurations.
    `detailed=False` omits costly local-area/cluster reports for parameter draws.
    """
    started = time.perf_counter()
    progress = progress_callback if progress_callback is not None else lambda message: None
    if not events:
        raise InputError("No hay eventos de irradiación.")
    uids = [event.uid for event in events]
    if len(set(uids)) != len(uids):
        raise InputError("UID de evento repetido; no se duplicará su dosis.")
    # Reference-point definition (113780) first: it is the device's own statement.
    events = fill_srp(events, equipment)
    from dermadose.entrada.research_policy import research_policy, prepare_events
    if research_policy(equipment.raw):
        # Enforce the same profile policy for Python callers and the CLI.
        # Research table registration must not mutate the caller's configuration.
        equipment = replace(equipment, raw=deepcopy(equipment.raw))
        events = prepare_events(events, equipment)
    from dermadose.entrada.research_policy import omit_negligible_invalid
    total_rdsr_ka_r = float(sum(ev.ka_r_gy for ev in events if ev.ka_r_gy is not None and math.isfinite(ev.ka_r_gy)))
    events, omitted_events = omit_negligible_invalid(events, equipment)
    for item in omitted_events:
        progress(f"AVISO: evento {item['event_index']} omitido: {item['reason']}.")
    registration_pose = None
    if "ct_registration" in equipment.patient:
        from dermadose.geometria.reference_frames import check_registration_pose
        registration_pose = check_registration_pose(equipment.patient["ct_registration"], events)
    # Validate and normalize before loading a potentially multi-million-face STL.
    events = tuple(normalize(event, equipment) for event in events)
    for event in events:
        equipment.validate_event(event, stage)
    for warning in equipment.warnings:
        progress("AVISO: " + warning)
    progress("Cargando y comprobando la superficie...")
    newly_loaded_surface = surface is None
    surface = sample_patient(equipment.patient) if surface is None else surface
    if newly_loaded_surface and surface.mesh is not None and len(surface.mesh.faces) >= 200_000:
        # Validation/splitting can leave large derived topology arrays cached.
        # The surface keeps its centroids, normals and areas independently.
        surface.mesh._cache.clear()
    progress(f"Superficie preparada: {len(surface.points_mm)} puntos de cálculo.")
    preflight = None
    if surface.mesh is not None:
        progress("Comprobando intersección geométrica preliminar de los haces...")
        preflight = geometry_preflight(events, equipment, surface.mesh.bounds)
        if equipment.registered_frames is not None:
            preflight["placement_evidence"] = {k: equipment.registered_frames.evidence.get(k) for k in (
                "ct_to_table_status", "room_reference_status", "origin_reference_i_mm", "readings_reference_mm")}
        if diagnostic_callback is not None:
            diagnostic_callback(preflight)
        progress(f"Haces con posible intersección: {preflight['possible_overlap_events']}/{len(events)}.")
        if not preflight["possible_overlap_events"]:
            raise InputError("Ningún rayo puede incidir en la superficie: los campos quedan fuera de sus límites. "
                             "Revise la referencia tablero–angiógrafo; consulte diagnostico_geometria.json si usa el lanzador.")
    surface_seconds = time.perf_counter()-started
    cache: OrderedDict[tuple, Projection] = OrderedDict()
    scatter_cache: dict = {}  # kernel calibration per beam quality and out-of-field receivers per geometry
    cache_bytes = 0
    cache_hits = 0
    projection_seconds = dosimetry_seconds = 0.
    total_rays = total_pairs = 0
    backends = set()
    backend_versions = {}
    pairs_available = True
    maps = EventMaps(len(surface.points_mm))
    total = np.zeros(len(surface.points_mm))
    reports = []
    for event_index, raw in enumerate(events, 1):
        progress(f"Calculando evento {event_index}/{len(events)}...")
        event_started = time.perf_counter()
        ev = raw
        sliced = event_slices(ev, equipment)
        event_map = np.zeros(len(surface.points_mm))
        subreports = []
        event_rays = event_pairs = 0
        event_pairs_available = True
        for piece in sliced:
            key = (piece.plane, piece.primary_deg, piece.secondary_deg, tuple(piece.table_mm),
                   piece.sid_mm, piece.sod_mm, piece.srp_mm, piece.field_width_mm, piece.field_height_mm,
                   piece.field_reference, piece.field_shape)
            geo = cache.get(key) if cache_geometry else None
            if geo is None:
                phase = time.perf_counter()
                geo = project(piece, equipment, surface)
                projection_seconds += time.perf_counter()-phase
                backends.add(geo.statistics['backend'])
                if geo.statistics.get('backend_version'):
                    backend_versions[geo.statistics['backend']] = geo.statistics['backend_version']
                pairs_available = pairs_available and geo.statistics.get('candidate_triangle_pairs_available', True)
                event_pairs_available = event_pairs_available and geo.statistics.get('candidate_triangle_pairs_available', True)
                event_rays += geo.statistics["rays_traced"]
                event_pairs += geo.statistics["candidate_triangle_pairs"]
                if cache_geometry:
                    cache[key] = geo
                    cache_bytes += _projection_bytes(geo)
                    # Memory-bounded LRU; the newest projection is always kept.
                    while cache_bytes > GEOMETRY_CACHE_BYTES and len(cache) > 1:
                        cache_bytes -= _projection_bytes(cache.popitem(last=False)[1])
            else:
                cache_hits += 1
                cache.move_to_end(key)
            phase = time.perf_counter()
            scatter_cache["geometry_key"] = key if cache_geometry else None
            piece_map, sub = _dose(piece, equipment, surface, stage, geo, scatter_cache)
            dosimetry_seconds += time.perf_counter()-phase
            event_map += piece_map
            subreports.append(sub)
        idx = int(np.argmax(event_map))
        illuminated = bool(np.any(event_map))
        at_max = max(subreports, key=lambda x: x.get("maximum_gy", 0.)).get("at_maximum") if subreports else None
        total_rays += event_rays
        total_pairs += event_pairs
        reports.append({"event_uid": ev.uid, "plane": ev.plane, "ka_r_gy": ev.ka_r_gy,
                        "kap_gy_m2": ev.kap_gy_m2, "status": ev.quality,
                        "table_coordinate_conversion": ev.original.get("table_coordinate_conversion"),
                        "geometry_recovery": ev.original.get("geometry_recovery"),
                        "sid_recovery": ev.original.get("sid_recovery"),
                        "sample_count": len(sliced),
                        "field_reference": ev.field_reference or equipment.geometry_for(ev.plane)["field_reference"],
                        "field_shape_assumption": ev.quality.get("field_size"),
                        "collimation_shape": ev.field_shape or "rectangular",
                        "collimation_shape_source": ev.quality.get("field_shape", "default_rectangular"),
                        "geometry_samples": [beam_view(piece, equipment) for piece in sliced],
                        "performance": {"seconds": time.perf_counter()-event_started,
                                        "rays_traced": event_rays,
                                        "candidate_triangle_pairs": event_pairs if event_pairs_available else None,
                                        "candidate_triangle_pairs_available": event_pairs_available},
                        "uniform_sweep_assumed": len(sliced)>1,
                        "maximum_gy": float(event_map[idx]),
                        "maximum_patient_point_mm": surface.points_mm[idx].tolist() if illuminated else None,
                        "irradiated_cells": int(np.count_nonzero(event_map)),
                        "irradiated_area_cm2_approx": float(np.sum(surface.area_mm2[event_map > 0])/100.),
                        "no_skin_intersection_warning": not illuminated,
                        "table_intersection_cells_per_sample": [x["table_cells"] for x in subreports],
                        "irp_verification": verify_irp(ev, equipment),
                        "factor_versions": {name: f.identifier for name, f in equipment.factors_for(ev).items()}
                        if stage != "free_air" else {},
                        "surface_factor_audit_per_sample": [x.get("surface_factor_audit") for x in subreports],
                        "scatter_kernel_per_sample": [x.get("scatter_kernel") for x in subreports]
                        if stage == "skin_dose" and equipment.scatter_kernel is not None else None,
                        "factor_ranges_per_sample": [x.get("component_ranges", {}) for x in subreports],
                        "factors_at_maximum": at_max if illuminated else None,
                        "default_factors": {k: v for x in subreports for k, v in (x.get("default_factors") or {}).items()},
                        "event_parameters": _event_parameters(ev, equipment)})
        # Accumulate in event order (same summation order as before) and keep
        # each event map sparsely: no events-by-surface matrix is allocated.
        total += event_map
        maps.append(event_map)
        progress(f"Evento {event_index}/{len(events)} completado en {time.perf_counter()-event_started:.2f} s "
                 f"({reports[-1]['irradiated_cells']} puntos irradiados).")
    if not np.any(total > 0):
        if preflight is not None and diagnostic_callback is not None:
            preflight["actual_irradiated_cells_per_event"] = [r["irradiated_cells"] for r in reports]
            preflight["status"] = "no_positive_dose"
            diagnostic_callback(preflight)
        raise InputError("Ningún rayo incide en la superficie de piel modelada; revisar campo, geometría y paciente. "
                         "Consulte diagnostico_geometria.json si usa el lanzador.")
    peak_index = int(np.argmax(total))
    peak_event_contributions = []
    for item, report in enumerate(reports):
        value = maps.value_at(item, peak_index)
        peak_event_contributions.append({
            "event_uid": report["event_uid"],
            "dose_at_global_psd_point_gy": value,
            "fraction_of_global_psd": value/float(total[peak_index]) if total[peak_index] > 0 else 0.,
            "event_own_maximum_gy": report["maximum_gy"],
        })
    peak_event_contributions.sort(key=lambda item: item["dose_at_global_psd_point_gy"], reverse=True)
    for rank, item in enumerate(peak_event_contributions, start=1):
        item["rank"] = rank
    # The native locator is no longer needed. Release it before constructing
    # adjacency/area reports for very large meshes on memory-limited machines.
    cache_entries = len(cache)
    cache.clear()
    if detailed and 'vtk_static_cell_locator' in backends:
        from dermadose.geometria.vtk_ray_backend import close_worker
        close_worker()
    progress("Calculando PSD y métricas de superficie...")
    metrics_started = time.perf_counter()
    neighbourhood_limit = equipment.raw.get('max_neighbourhood_faces', 0)  # 0: no limit
    if isinstance(neighbourhood_limit, bool) or not isinstance(neighbourhood_limit, int) or neighbourhood_limit < 0:
        raise InputError('max_neighbourhood_faces debe ser un entero >= 0 (0 permite el cálculo sin límite).')
    compute_neighbourhood = detailed and (surface.mesh is None or neighbourhood_limit == 0
                                         or len(surface.points_mm) <= neighbourhood_limit)
    if detailed and not compute_neighbourhood:
        progress('Media local de 1 cm² no calculada por el tamaño de la malla; PSD puntual y mapa completos.')
    from dermadose.entrada.default_factors import summarize, text as default_factors_text
    default_factors = summarize(reports)
    default_factors_note = default_factors_text(default_factors)
    if default_factors_note:
        progress("AVISO: " + default_factors_note)
    kernel_off = sum(1 for r in reports if (r["default_factors"].get("backscatter") or {}).get("kernel_off"))
    summary = {
        "status": "research_unvalidated_no_clinical_use",
        "quantity": {"free_air": "free_in_air_kerma_at_skin_Gy",
                     "calibrated_air": "calibrated_incident_air_kerma_at_skin_Gy",
                     "skin_dose": f"entrance_absorbed_dose_in_{equipment.raw.get('dose_medium')}_Gy"}[stage],
        "quantity_interpretation": (
            "Surface water kerma from the tabulated formalism, interpreted as approximate absorbed dose "
            "under its electron-equilibrium assumptions; no specified skin depth."
            if stage == "skin_dose" and equipment.surface_factor_provider is not None
            else "Quantity under the configured model assumptions; no clinical validation implied."),
        "stage": stage, "events": reports, "event_count": len(reports),
        "total_rdsr_ka_r_gy": total_rdsr_ka_r,
        "omitted_events": omitted_events,
        "default_factors": default_factors,
        "psd_point_gy": float(total[peak_index]),
        **{name: float(total[peak_index]) for name in _maximum_names(stage)},
        "psd_point_definition": {
            "free_air": "máximo de kerma en aire trasladado (sin correcciones de equipo ni superficie)",
            "calibrated_air": "máximo de kerma incidente corregido (CF, perfil y mesa)",
            "skin_dose": f"máximo de dosis superficial modelada en {equipment.raw.get('dose_medium')}; sin profundidad cutánea asignada"}[stage],
        "dose_medium": equipment.raw.get("dose_medium") if stage == "skin_dose" else None,
        "psd_point_patient_mm": surface.points_mm[peak_index].tolist(),
        "global_psd_event_contributions": peak_event_contributions,
        "psd_neighbourhood_1cm2": neighbourhood_psd(surface, total) if compute_neighbourhood else None,
        "psd_neighbourhood_1cm2_status": ('requested' if compute_neighbourhood else
                                         'not_computed_mesh_budget' if detailed else 'not_requested'),
        "max_neighbourhood_faces": neighbourhood_limit,
        "surface_dose_area_approx": dose_area_summary(surface, total),
        "spatial_resolution_target_mm": equipment.patient["resolution_mm"] if surface.kind != "mesh" else None,
        "surface_metrics": surface_metrics(surface, total, equipment.raw.get("dose_area_thresholds_gy")) if detailed else None,
        "mesh_geometry": mesh_quality(surface.mesh) if surface.mesh is not None and detailed else None,
        "uncertainty": uncertainty(equipment, stage, events),
        "events_outside_model": [r["event_uid"] for r in reports if r["no_skin_intersection_warning"]],
        "calibration_versions": {k: f.identifier for k, f in equipment.factors.items()},
        "factor_metadata": _factor_metadata(equipment),
        "surface_factor_dataset": equipment.surface_factor_provider.dataset.metadata
            if equipment.surface_factor_provider is not None and stage == "skin_dose" else None,
        "scatter_kernel": _kernel_summary(equipment, stage, reports),
        "configuration_version": equipment.version,
        "configuration_warnings": list(equipment.warnings),
        "beam_characterization": equipment.raw.get("_profile", {}).get("beam_characterization"),
        "assumptions": [_collimation_assumption(events) + "; perfil uniforme salvo beam_profile calibrado",
                        ("Paciente rígido registrado en el tablero. Mesa nivelada, sin giro y quieta durante cada evento."
                         if equipment.registered_frames else "Paciente rígido y centrado según configuración"),
                        *_table_angle_warnings(events),
                        *([f"{len(omitted_events)} evento(s) omitido(s): "
                           + "; ".join(f"evento {o['event_index']}, {o['reason']}" for o in omitted_events)]
                          if omitted_events else []),
                        *([texto] if (texto := _texto_huecos(events)) else []),
                        *([default_factors_note] if default_factors_note else []),
                        *([f"Núcleo de retrodispersión desactivado en {kernel_off} evento(s) con retrodispersión por defecto: "
                           "un valor constante no permite calibrarlo"] if kernel_off else []),
                        *([f"SID nula o ausente en el RDSR en {n_sid} evento(s): se tomó la de eventos próximos del mismo "
                           "plano (solo cambia el tamaño del campo en la piel)"]
                          if (n_sid := sum(1 for ev in events if str(ev.quality.get('sid_mm', '')).startswith('estimated_from'))) else []),
                        "Mapa calculado sobre puntos de superficie; sin transporte Monte Carlo"] + (
                            [("Malla de caras de resolución desigual. La precisión física del registro requiere verificación independiente."
                              if equipment.registered_frames else
                              "Malla suministrada: procedencia anatómica y registro no verificados; resolución desigual de caras")]
                            if surface.kind == "mesh" else []) + missing_data_assumptions(events) + (
                            [KERNEL_ASSUMPTION] if stage == "skin_dose" and equipment.scatter_kernel is not None else []),
    }
    if preflight is not None:
        summary["geometry_preflight"] = {k: v for k, v in preflight.items() if k != "events"}
    if "table_calibration" in equipment.geometry:
        summary["table_calibration"] = equipment.geometry["table_calibration"]
        summary["table_placement"] = "legacy_placement"
    if equipment.registered_frames is not None:
        evidence = equipment.registered_frames.evidence
        summary["ct_registration"] = evidence
        summary["patient_coordinate_system"] = "CT_LPS_mm"
        room = evidence.get("room_reference_status", "")
        summary["table_placement"] = "marker_reference" if room == "measured_marker" else "estimated_reference"
        summary["placement_chain"] = {
            "frames": "C (TC, LPS) -> T (tablero, borde de cabecera) -> I (isocentro)",
            "ct_to_table": evidence.get("ct_to_table_status"),
            "table_to_isocenter": room,
            "motion_matrix_unknown_readings": evidence.get("motion_matrix_unknown_readings"),
            "M_T_from_C": evidence.get("M_T_from_C"),
            "t0_origin_table_in_isocenter_mm": evidence.get("origin_reference_i_mm"),
            "m0_readings_long_lat_height_mm": evidence.get("readings_reference_mm"),
            "support_adjustment": evidence.get("support_adjustment")}
        registration = equipment.patient.get("ct_registration", {})
        if isinstance(registration, dict) and registration.get("anchor_ct_lps_mm") is not None:
            summary["registration_anchor_patient_mm"] = registration["anchor_ct_lps_mm"]
            summary["registration_anchor_definition"] = registration.get("anchor_definition")
        room_estimate = evidence.get("room_reference_estimate") or {}
        if room_estimate.get("target_ct_lps_mm") is not None:
            summary["placement_target_patient_mm"] = room_estimate["target_ct_lps_mm"]
        estimated = [name for name, status in (("TC → tablero", evidence.get("ct_to_table_status")),
                                               ("tablero → isocentro", room)) if str(status).startswith("estimated")]
        support = evidence.get("support_adjustment") or {}
        if support.get("status") in ("lifted", "lowered"):
            lift = float(support["vertical_lift_mm"])
            summary["assumptions"].append(
                f"La malla se {'elevó' if lift > 0 else 'bajó'} {abs(lift):.0f} mm respecto al anclaje para que la "
                "espalda apoye en la colchoneta. Ver placement_chain.support_adjustment.")
        if estimated:
            summary["assumptions"].append("Eslabones de colocación estimados, no medidos: " + ", ".join(estimated)
                                          + ". Ver placement_chain y ct_registration.")
    if registration_pose is not None:
        summary["intervention_pose"] = registration_pose
    summary["performance"] = {"total_seconds": time.perf_counter()-started, "surface_preparation_seconds": surface_seconds,
                              "projection_seconds": projection_seconds, "dosimetry_seconds": dosimetry_seconds,
                              "metrics_seconds": time.perf_counter()-metrics_started,
                              "geometry_cache_entries": cache_entries, "geometry_cache_limit_bytes": GEOMETRY_CACHE_BYTES,
                              "event_maps_stored_values": int(sum(len(maps.nonzero(i)[0]) for i in range(len(maps)))),
                              "projection_cache_hits": cache_hits, "rays_traced": total_rays,
                              "candidate_triangle_pairs": total_pairs if pairs_available else None,
                              "candidate_triangle_pairs_available": pairs_available,
                              "raytrace_backends": sorted(backends), "surface_samples": len(total),
                              "raytrace_backend_versions": backend_versions,
                              "timing_excludes_export": True}
    if compute_neighbourhood:
        summary['psd_neighbourhood_1cm2_status'] = ('computed' if summary['psd_neighbourhood_1cm2'] is not None
                                                  else 'unavailable_spatial_sampling')
    if surface.mesh is not None and len(surface.mesh.faces) >= 200_000:
        surface.mesh._cache.clear()
        surface.__dict__.pop('face_graph', None)
    return Calculation(surface, total, maps, summary)
