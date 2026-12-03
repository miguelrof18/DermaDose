"""Philips Azurion profile and read-only compatibility inspection.

No patient identifiers are included in the report. The original DICOM is never edited.
"""
from dataclasses import replace
from collections import Counter
import argparse
import json
import math
from pathlib import Path

from .domain import InputError
from .rdsr import read_rdsr, ALUMINIUM_FILTERS

SOURCES = {
    'ifu': 'https://www.documents.philips.com/assets/Instruction%20for%20Use/20201222/c122581e1172411b8c0eac9900949a77.pdf',
    'clarityiq': 'https://www.philips.com/c-dam/b2bhc/master/landing-pages/queen-alexandra/philips-igt-azurion-clarityiq-whitepaper.pdf',
}
SPECIFICATION = {
    'manufacturer': 'Philips', 'model': 'Azurion',
    'minimum_tube_assembly_total_al_equivalent_mm': 2.5,
    'tube_inherent_al_equivalent_mm': 0.8,
    'included_filter_plate_al_mm': 1.7,
    'anode_angle_deg': 11.0,
    'assembly_max_kvp': 125.0,
    'minimum_is_not_measured_total_filtration': True,
    'spectrabeam_added_filters_mm': [{'al': 1.0, 'cu': v} for v in (0.1, 0.4, 0.9)],
    'scope': 'Published family specifications; verify tube, software release and beam limiting device at installation.',
    'sources': SOURCES,
}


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
    if len(donors) != 2 or abs(donors[0].sid_mm - donors[1].sid_mm) > 0.1:
        return None
    return dict(value_mm=donors[0].sid_mm, original_mm=event.sid_mm,
                source_event_uids=[e.uid for e in donors],
                source_values_mm=[e.sid_mm for e in donors],
                method='agreeing_nearby_events_same_plane')


_DISTANCE_FIELDS = ('sid_mm', 'sod_mm', 'srp_mm')


def _valid_distance(value):
    return value is not None and math.isfinite(value) and value > 0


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
    profile = equipment.raw.get('azurion_profile', {})
    if not profile:
        return tuple(events)
    if profile.get('name') != 'philips_azurion':
        raise InputError('azurion_profile.name debe ser philips_azurion.')
    if profile.get('tube_model') == 'MRC 200 0407':
        from .mrc200 import validate_configuration
        validate_configuration(events, equipment)
    research = profile.get('allow_research_assumptions') is True
    if not research and not all(profile.get(k) is True for k in
                                ('fixed_filtration_characterized', 'geometry_characterized', 'calibration_characterized')):
        raise InputError('Azurion: faltan caracterización de filtración fija, geometría o calibración. Consulte python -m skindose_verifier.azurion.')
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
                quality['sid_mm'] = 'estimated_from_agreeing_nearby_events'
        if (research and profile.get('recover_missing_geometry', True) is True
                and any(not _valid_distance(getattr(event, key)) for key in ('sod_mm', 'srp_mm'))):
            geometry = _recover_geometry(events, index - 1)
            if geometry:
                for key, value in geometry['values_mm'].items():
                    if not _valid_distance(getattr(event, key)):
                        updates[key] = value
                        quality[key] = 'estimated_from_matching_bracketing_events'
                updates['original'] = {**event.original, 'geometry_recovery': geometry}
        for name in _DISTANCE_FIELDS:
            if name in updates:
                continue
            value = getattr(event, name)
            if value is None or not math.isfinite(value) or value <= 0:
                invalid = ', '.join(f'{key}={getattr(event, key)}' for key in ('sid_mm', 'sod_mm', 'srp_mm')
                                    if getattr(event, key) is None or not math.isfinite(getattr(event, key)) or getattr(event, key) <= 0)
                raise InputError(
                    f'Azurion: evento {index}/{len(events)} (UID {event.uid}) con distancias inválidas: {invalid}. '
                    f'Kerma de referencia: {event.ka_r_gy} Gy. No hay una recuperación admisible para estas distancias. '
                    'Se necesitan distancias válidas del evento para continuar.')
        updates['quality'] = quality
        result.append(replace(event, **updates))
    return tuple(result)


def inspect_azurion(path, fixed_al_mm=None):
    report = read_rdsr(path)
    # Exports differ in the exact strings ("Philips Medical Systems", "Azurion 7 M20"...).
    if 'philips' not in report.manufacturer.casefold() or 'azurion' not in report.model.casefold():
        raise InputError('El RDSR no identifica Philips/Azurion.')
    filters = Counter()
    missing = Counter()
    families = Counter()
    for e in report.events:
        al = sum(p['selected_mm'] for p in e.original.get('filter_stack', [])
                 if (p['material_scheme'], p['material_code']) in ALUMINIUM_FILTERS)
        filters[(e.quality['filtration_mm_cu'], al, e.filtration_mm_cu)] += 1
        for name in ('sid_mm', 'sod_mm', 'srp_mm', 'field_width_mm', 'field_height_mm'):
            if getattr(e, name) is None or getattr(e, name) <= 0:
                missing[name] += 1
        if e.table_mm is None:
            missing['table_mm'] += 1
        if fixed_al_mm is not None and e.filtration_mm_cu is not None:
            families[(round(fixed_al_mm + al, 8), e.filtration_mm_cu)] += 1
    out = {'device': {'manufacturer': report.manufacturer, 'model': report.model},
           'event_count': len(report.events), 'published_specification': SPECIFICATION,
           'filter_groups': [{'status':k[0], 'added_al_mm':k[1], 'added_cu_mm':k[2], 'events':v} for k,v in filters.items()],
           'missing_or_nonpositive_geometry': dict(missing),
           'physical_calculation_ready': False,
           'note': 'Reading compatibility is not physical validation. Fixed filtration, coordinate mapping and calibrations require installation data.'}
    if fixed_al_mm is not None:
        from .surface_factors import benmakhlouf_2011
        dataset = benmakhlouf_2011()
        checks=[]
        for (al,cu),count in families.items():
            try:
                # Only assesses the filtration coordinate; full kVp and local field checks are separate.
                table = dataset.tables['clinical'].get((al,))
                if table is None: raise InputError('Familia Al no tabulada')
                cu_nodes=table.nodes['added_cu_mm']
                if cu < cu_nodes[0] or cu > cu_nodes[-1]:
                    raise InputError(f'Cu fuera de dominio [{cu_nodes[0]}, {cu_nodes[-1]}]')
                checks.append({'total_al_mm':al,'cu_mm':cu,'events':count,'filtration_supported':True})
            except InputError as exc:
                checks.append({'total_al_mm':al,'cu_mm':cu,'events':count,'filtration_supported':False,'reason':str(exc)})
        out['hypothetical_fixed_al_mm']=fixed_al_mm
        out['candidate_table_families']=checks
    return out


def main():
    parser=argparse.ArgumentParser(description='Inspección Azurion sin cálculo ni modificación del RDSR')
    parser.add_argument('rdsr',type=Path)
    parser.add_argument('--fixed-al-mm',type=float,help='Hipótesis explícita para estudiar familias; no modifica el equipo')
    args=parser.parse_args()
    try: print(json.dumps(inspect_azurion(args.rdsr,args.fixed_al_mm),indent=2,ensure_ascii=False))
    except InputError as exc: parser.exit(2,str(exc)+'\n')

if __name__=='__main__':main()
