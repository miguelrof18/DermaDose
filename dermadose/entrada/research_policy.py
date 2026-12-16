"""Política de investigación para datos que faltan o son inválidos en el RDSR.

Genérica para cualquier equipo. El bloque de configuración se llama
``research_policy``; ``azurion_profile`` (nombre anterior a 0.12.0) se sigue
leyendo con el mismo significado.

Claves: ``allow_research_assumptions``, ``recover_missing_sid``,
``recover_missing_geometry``, ``reference_table_from_first_event`` y, para
validaciones propias de un tubo, ``tube_model``.
"""
from dataclasses import replace
import math

from dermadose.domain import InputError

POLICY_KEYS = ("research_policy", "azurion_profile")
LEGACY_NAMES = ("philips_azurion", "generic")


def research_policy(raw: dict) -> dict:
    """The policy block, whichever name it uses; empty when there is none."""
    present = [key for key in POLICY_KEYS if raw.get(key)]
    if len(present) > 1:
        raise InputError("Use research_policy o azurion_profile (nombre anterior), no ambos.")
    if not present:
        return {}
    policy = dict(raw[present[0]])
    name = policy.pop("name", None)
    if present[0] == "azurion_profile" and name not in LEGACY_NAMES:
        raise InputError("azurion_profile.name debe ser philips_azurion o generic (o use research_policy).")
    return policy


def _recover_sid(events, index):
    event = events[index]
    candidates = []
    for j in range(max(0, index - 3), min(len(events), index + 4)):
        other = events[j]
        if (j == index or other.plane != event.plane or other.sid_mm is None
                or not math.isfinite(other.sid_mm) or other.sid_mm <= event.sod_mm):
            continue
        if all(a is not None and b is not None and abs(a - b) <= 2
               for a, b in ((event.primary_deg, other.primary_deg),
                            (event.secondary_deg, other.secondary_deg))):
            candidates.append((j, other))
    before = [e for j, e in candidates if j < index]
    after = [e for j, e in candidates if j > index]
    donors = [before[-1], after[0]] if before and after else (
        before[-2:] if before else after[:2])
    if len(donors) == 2 and abs(donors[0].sid_mm - donors[1].sid_mm) <= 0.1:
        return dict(value_mm=donors[0].sid_mm, original_mm=event.sid_mm,
                    source_event_uids=[e.uid for e in donors],
                    source_values_mm=[e.sid_mm for e in donors],
                    method='agreeing_nearby_events_same_plane')
    if not candidates:
        # Ningún vecino con la misma proyección (p. ej. una angulación usada una sola vez): se toma la SID
        # del evento válido del mismo plano más próximo en el tiempo, entre los 3 anteriores y posteriores.
        same_plane = [(j, events[j]) for j in range(max(0, index - 3), min(len(events), index + 4))
                      if j != index and events[j].plane == event.plane and events[j].sid_mm is not None
                      and math.isfinite(events[j].sid_mm) and events[j].sid_mm > event.sod_mm]
        if not same_plane:
            return None
        nearest = min(same_plane, key=lambda item: (_seconds_apart(event, item[1], index, item[0]), item[0] < index))[1]
        values = sorted({round(e.sid_mm, 1) for _, e in same_plane})
        return dict(value_mm=nearest.sid_mm, original_mm=event.sid_mm,
                    source_event_uids=[nearest.uid], source_values_mm=[nearest.sid_mm],
                    range_of_nearby_values_mm=[values[0], values[-1]],
                    method='nearest_event_same_plane_other_projection')
    # Los vecinos de la misma proyección no coinciden (el detector se movió, p. ej. entre 1195 y 1105 mm) o
    # solo hay uno: se toma el del evento más próximo en el tiempo. La SID solo cambia el tamaño del campo en
    # la piel (proporcional a 1/SID), no el kerma, así que la dosis por unidad de área no depende de ella.
    nearest = min(candidates, key=lambda item: (_seconds_apart(event, item[1], index, item[0]), item[0] < index))[1]
    values = sorted({round(e.sid_mm, 1) for _, e in candidates})
    return dict(value_mm=nearest.sid_mm, original_mm=event.sid_mm,
                source_event_uids=[nearest.uid], source_values_mm=[nearest.sid_mm],
                range_of_nearby_values_mm=[values[0], values[-1]],
                method='nearest_event_same_projection')


def _seconds_apart(event, other, index, other_index):
    """Segundos entre dos eventos por su hora DICOM; sin hora, la distancia en número de eventos."""
    from datetime import datetime
    def moment(value):
        digits = ''.join(ch for ch in str(value or '') if ch.isdigit() or ch == '.')
        try:
            return datetime.strptime(digits.split('.')[0][:14], '%Y%m%d%H%M%S')
        except ValueError:
            return None
    a, b = moment(event.timestamp), moment(other.timestamp)
    return abs((a - b).total_seconds()) if a and b else float(abs(index - other_index)) * 1e6


_DISTANCE_FIELDS = ('sid_mm', 'sod_mm', 'srp_mm')


def _valid_distance(value):
    return value is not None and math.isfinite(value) and value > 0


# Eventos con geometría inválida que se omiten si su kerma es despreciable: por debajo de 0,1 mGy o del
# 0,1 % del kerma de referencia total. Su dosis en piel no puede superar su kerma, así que el error que se
# introduce al omitirlos está acotado por ese valor.
NEGLIGIBLE_KA_R_GY = 1e-4
NEGLIGIBLE_KA_R_FRACTION = 1e-3


def _total_ka_r(events):
    return sum(e.ka_r_gy for e in events if e.ka_r_gy is not None and math.isfinite(e.ka_r_gy) and e.ka_r_gy > 0)


def negligible_kerma(event, total_gy):
    ka = event.ka_r_gy
    return (ka is not None and math.isfinite(ka) and ka >= 0
            and (ka < NEGLIGIBLE_KA_R_GY or (total_gy > 0 and ka < NEGLIGIBLE_KA_R_FRACTION * total_gy)))


def _invalid_distances(event, equipment):
    """Distancias que normalize() no podría usar: ausentes sin valor en el perfil, o no positivas."""
    geometry = equipment.geometry_for(event.plane) if hasattr(equipment, 'geometry_for') else {}
    invalid = []
    for name, key in (('sid_mm', 'source_to_detector_mm'), ('sod_mm', 'source_to_isocenter_mm'),
                      ('srp_mm', 'source_to_irp_mm')):
        value = getattr(event, name)
        if value is None:
            if not _valid_distance(geometry.get(key)):
                invalid.append(f'{name}=None')
        elif not math.isfinite(value) or value <= 0:
            invalid.append(f'{name}={value}')
    return invalid


def omit_negligible_invalid(events, equipment):
    """Separar los eventos con geometría inválida y kerma despreciable. Devuelve (eventos, omitidos)."""
    events = tuple(events)
    total = _total_ka_r(events)
    kept, omitted = [], []
    unknown_dose_allowed = research_policy(getattr(equipment, 'raw', {}) or {}).get('allow_research_assumptions') is True
    for index, event in enumerate(events, 1):
        invalid = _invalid_distances(event, equipment)
        kerma = event.ka_r_gy
        if unknown_dose_allowed and (kerma is None or not math.isfinite(kerma) or kerma < 0):
            omitted.append({'event_index': index, 'event_uid': event.uid, 'ka_r_gy': None,
                            'fraction_of_total_ka_r': None, 'invalid_distances': invalid,
                            'reason': 'sin kerma de referencia ni KAP para estimarlo: su dosis no se incluye'})
        elif invalid and negligible_kerma(event, total):
            omitted.append({'event_index': index, 'event_uid': event.uid, 'ka_r_gy': event.ka_r_gy,
                            'fraction_of_total_ka_r': event.ka_r_gy / total if total else None,
                            'invalid_distances': invalid,
                            'reason': 'geometría inválida y kerma despreciable (< 0,1 mGy o < 0,1 % del total)'})
        else:
            kept.append(event)
    if omitted and not kept:
        raise InputError('Ningún evento tiene geometría válida.')
    return tuple(kept), omitted


def _recover_geometry(events, index):
    """Use bracketing events only when their recorded geometry agrees."""
    if not 0 < index < len(events) - 1:
        return None
    event = events[index]
    before, after = events[index - 1], events[index + 1]
    if (not event.plane or event.table_system is None or event.table_mm is None
            or not all(math.isfinite(v) for v in event.table_mm)
            or event.primary_deg is None or event.secondary_deg is None
            or not all(math.isfinite(v) for v in (event.primary_deg, event.secondary_deg))
            or any(e.primary_end_deg is not None or e.secondary_end_deg is not None
                   for e in (event, before, after))):
        return None
    for donor in (before, after):
        if (donor.plane, donor.table_system, donor.table_mm, donor.primary_deg, donor.secondary_deg) != (
                event.plane, event.table_system, event.table_mm, event.primary_deg, event.secondary_deg):
            return None
    values = {}
    for key in _DISTANCE_FIELDS:
        left, right, original = (getattr(e, key) for e in (before, after, event))
        if (not _valid_distance(left) or not _valid_distance(right)
                or not math.isclose(left, right, abs_tol=0.1, rel_tol=0)):
            return None
        if _valid_distance(original) and not math.isclose(original, left, abs_tol=0.1, rel_tol=0):
            return None
        values[key] = original if _valid_distance(original) else left
    if values['sid_mm'] <= values['sod_mm']:
        return None
    return {
        'method': 'matching_bracketing_events',
        'source_event_uids': [before.uid, after.uid],
        'original_mm': {key: getattr(event, key) for key in _DISTANCE_FIELDS},
        'values_mm': values,
    }


def prepare_events(events, equipment):
    """Recover supported geometry gaps in research configurations."""
    profile = research_policy(equipment.raw)
    if not profile:
        return tuple(events)
    if profile.get('tube_model') == 'MRC 200 0407':
        from dermadose.entrada.mrc200 import validate_configuration
        validate_configuration(events, equipment)
    research = profile.get('allow_research_assumptions') is True
    if not research and not all(profile.get(k) is True for k in
                                ('fixed_filtration_characterized', 'geometry_characterized', 'calibration_characterized')):
        raise InputError('Política de investigación desactivada y el equipo no declara caracterizadas la filtración fija, '
                         'la geometría y la calibración (fixed_filtration_characterized, geometry_characterized, '
                         'calibration_characterized).')
    events = tuple(events)
    result = []
    registered = getattr(equipment, 'registered_frames', None) is not None
    reference_from_first = profile.get('reference_table_from_first_event') and not registered
    if reference_from_first:
        if not research:
            raise InputError('Referencia de mesa desde primer evento solo permitida como hipótesis de investigación explícita.')
        system = equipment.geometry["table_coordinates"]
        keys = ("table_lat", "table_long", "table_height") if system == "legacy" else ("table_x_iso", "table_y_iso", "table_z_iso")
        first = next((e for e in events if e.table_mm is not None), None)
        if first is None:
            raise InputError("No hay posición de mesa para establecer la referencia provisional.")
        if first.table_system == system:
            first_table = first.table_mm
        elif all(key in first.original for key in keys):
            first_table = tuple(first.original[key][0]["value"] for key in keys)
        elif first.table_system == "isocenter" and system == "legacy":
            # Isocenter-relative positions are not absolute legacy readings.
            # normalize() converts them without subtracting a second origin.
            first_table = None
        else:
            raise InputError("Sistema de lecturas de mesa incompatible con la referencia provisional.")
        if first_table is not None:
            equipment.geometry['table_origin_mm'] = list(first_table)
    total_ka_r = _total_ka_r(events)
    for index, event in enumerate(events, 1):
        updates = {}
        quality = dict(event.quality)
        if reference_from_first:
            quality['table_reference'] = 'research_reference_first_event_not_clinical_registration'
        elif registered:
            room = equipment.registered_frames.evidence.get('room_reference_status', '')
            quality['table_reference'] = ('fixed_tabletop_marker_reference' if room == 'measured_marker'
                                          else 'estimated_room_reference_' + room.removeprefix('estimated_'))
        if (research and profile.get('recover_missing_sid', True) is True
                and (event.sid_mm is None or not math.isfinite(event.sid_mm) or event.sid_mm <= 0)
                and all(v is not None and math.isfinite(v) and v > 0
                        for v in (event.sod_mm, event.srp_mm))):
            recovery = _recover_sid(events, index - 1)
            if recovery:
                updates['sid_mm'] = recovery['value_mm']
                updates['original'] = {**event.original, 'sid_recovery': recovery}
                quality['sid_mm'] = ('estimated_from_agreeing_nearby_events'
                                     if recovery['method'] == 'agreeing_nearby_events_same_plane'
                                     else 'estimated_from_nearest_event_same_projection'
                                     if recovery['method'] == 'nearest_event_same_projection'
                                     else 'estimated_from_nearest_event_same_plane')
        if (research and profile.get('recover_missing_geometry', True) is True
                and any(not _valid_distance(getattr(event, key)) for key in ('sod_mm', 'srp_mm'))):
            geometry = _recover_geometry(events, index - 1)
            if geometry:
                for key, value in geometry['values_mm'].items():
                    if not _valid_distance(getattr(event, key)):
                        updates[key] = value
                        quality[key] = 'estimated_from_matching_bracketing_events'
                updates['original'] = {**event.original, 'geometry_recovery': geometry}
        updates['quality'] = quality
        result.append(replace(event, **updates))
    if research:
        # Cualquier otro hueco (distancias, ángulos, mesa, campo, kVp, filtración, kerma): regla general.
        from dermadose.entrada.huecos import rellenar
        result = list(rellenar(result, equipment))
    for index, event in enumerate(result, 1):
        invalid = _invalid_distances(event, equipment)
        if invalid and not negligible_kerma(event, total_ka_r):
            raise InputError(
                f'Evento {index}/{len(result)} (UID {event.uid}) con distancias inválidas: {", ".join(invalid)}. '
                f'Kerma de referencia: {event.ka_r_gy} Gy. Ningún otro evento ni el perfil del equipo permiten '
                'completarlas. Se necesitan distancias válidas del evento para continuar.')
    return tuple(result)
