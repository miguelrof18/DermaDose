"""Ejemplos con RDSR, equipo JSON y STL locales; entradas inmutables.

Coloca siempre la malla con la misma cadena (docs/sistemas_de_referencia.md):

    TC (C, LPS) --M_T<-C--> tablero (T) --t_k = t_0 + S (m_k - m_0)--> isocentro (I)

Cada eslabón se toma medido o explícito si existe y, si no, se estima con una
hipótesis declarada que queda en configuracion_efectiva.json y en los resultados:

* M_T<-C: registro_tc.json (DermaDose Surface o marcas) o, si falta, estimación
  automática (postura del RDSR, punto diana del TC, colchoneta y distancia a la
  cabecera). Los maniquíes ICRP se colocan con la cabeza en el borde del tablero,
  centrados y apoyados en la colchoneta; el XCAT (solo pruebas), por sus hombros.
* t_0, m_0: marcador medido del perfil de mesa o, si falta, punto diana en el
  isocentro en el evento de referencia.
* S: perfil de mesa; una lectura sin caracterizar detiene el cálculo si cambia.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import numpy as np

from dermadose import DATA_DIR
from dermadose.entrada.profile import is_simple_profile, to_internal
from dermadose.entrada.research_policy import research_policy
from dermadose.salida.archivos import AUDITORIA, escribir_json


TRUNK_HALF_WIDTH_MM = 150.
# Distancia del borde de cabecera del tablero a los hombros (parte superior de las cabezas humerales,
# línea media posterior) si el perfil no da patient.shoulders_from_head_edge_mm; --distancia-hombros-mm
# la cambia en un cálculo. La usan los maniquíes (ICRP, XCAT) y la TC sin registro en el tablero.
DEFAULT_SHOULDER_DISTANCE_MM = 300.
# Apoyo del maniquí: la espalda, franja de ±BACK_HALF_WIDTH_MM de la línea media (escalada a la estatura)
# entre los hombros y el ombligo; ni las manos ni los glúteos.
BACK_HALF_WIDTH_MM = 100.
REFERENCE_STATURE_MM = 1760.
SHOULDER_TO_NAVEL_FRACTION = 0.23   # ICRP AM: 401 mm de 1760 mm, para maniquíes sin ombligo documentado


class ExampleError(ValueError):
    pass


# Espesor de la colchoneta bajo el paciente respecto al espesor sin carga: la colchoneta se considera rígida
# (no se comprime con el paciente), así que el paciente queda sobre su espesor completo.
# --espesor-colchoneta-mm lo cambia en un cálculo.
MATTRESS_LOADED_FRACTION = 1.0

def read_json(path):
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ExampleError(f'El JSON debe contener un objeto: {path}')
    return data


def choose(paths, label, requested=None, interactive=False, input_fn=input):
    paths = sorted((p.resolve() for p in paths), key=lambda p: p.name.casefold())
    if requested is not None:
        target = Path(requested).resolve()
        if target not in paths:
            raise ExampleError(f'{label}: archivo no disponible: {requested}')
        return target
    if len(paths) == 1:
        return paths[0]
    if not paths:
        raise ExampleError(f'No se encuentra {label} en el ejemplo.')
    if not interactive:
        raise ExampleError(f'Hay varios archivos de {label}: ' + ', '.join(p.name for p in paths))
    print(f'Seleccione {label}:')
    for i, path in enumerate(paths, 1):
        print(f'  {i}: {path.name}')
    answer = input_fn('Número: ').strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(paths):
        raise ExampleError('Selección inválida.')
    return paths[int(answer)-1]


def prepare_example(folder, *, config=None, rdsr=None, mesh=None,
                    interactive=False, input_fn=input,
                    data_directory=None, table_calibration=None, ct_registration=None, pad_mm=None,
                    phantom_dirs=()):
    """Select the inputs of a case folder; placement is resolved in ``place_patient``."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise ExampleError(f'No existe la carpeta: {folder}')
    resources = Path(data_directory) if data_directory else DATA_DIR
    entries = [p for p in folder.iterdir() if p.is_file()]
    def local(value):
        return None if value is None else folder/Path(value)
    configs, rejected = [], []
    for path in entries:
        if path.suffix.lower() == '.json':
            try:
                data = read_json(path)
                if all(k in data for k in ('version','manufacturer','model','geometry','factors')) or is_simple_profile(data):
                    configs.append(path)
                elif path.name.lower().startswith(('equipo', 'perfil')):
                    rejected.append(f'{path.name}: no es un perfil de equipo (faltan los bloques del formato interno '
                                    'o del simplificado)')
            except (ValueError, OSError) as exc:
                if config and path.resolve() == local(config).resolve():
                    raise
                rejected.append(f'{path.name}: no se puede leer como JSON ({exc})')
    if config is not None:
        explicit = local(config).resolve()
        if explicit not in configs and explicit.is_file():
            configs.append(explicit)
    if not configs and config is None:
        detail = ('; '.join(rejected) if rejected else
                  'no hay ningún .json de perfil (copie a la carpeta el perfil de su equipo; '
                  'hay perfiles en equipos/)')
        raise ExampleError(f'No se encuentra configuración de equipo en {folder}: {detail}.')
    config_path = choose(configs, 'configuración de equipo', local(config), interactive, input_fn)
    data = deepcopy(read_json(config_path))
    if is_simple_profile(data):
        data = to_internal(data, config_path.parent)
    if ('reference_table_from_first_event' in (data.get('research_policy') or data.get('azurion_profile') or {})
            and 'table_calibration' not in data.get('geometry', {}) and table_calibration is None):
        # Profiles before 0.7.0 placed the table from the first event.
        raise ExampleError(f'{config_path.name} es un perfil anterior a DermaDose 0.7.0 (referencia de mesa '
                           'desde el primer evento). Use un perfil actual de equipos/ '
                           'y retire la copia antigua de la carpeta del caso.')
    dicom = choose([p for p in entries if p.suffix.lower()=='.dcm'], 'RDSR (.dcm)', local(rdsr), interactive, input_fn)
    candidates = [p for p in entries if p.suffix.lower()=='.stl']
    from dermadose.entrada.paciente import datos_paciente, leer_datos_caso
    patient_data = datos_paciente(dicom, leer_datos_caso(folder))
    if interactive and mesh is None:
        answer = input_fn('Superficie: 1 = Maniquí ICRP, 2 = malla propia de la carpeta: ').strip()
        if answer not in ('1', '2'):
            raise ExampleError('Seleccione 1 o 2.')
        mesh = {'1': 'icrp', '2': 'patient'}[answer]
    if mesh in ('icrp', 'fantoma', 'maniqui'):
        mesh = 'auto'
    phantom_selection = None
    if mesh == 'auto':
        from dermadose.geometria.maniquies import elegir
        try:
            phantom_selection = elegir(patient_data, phantom_dirs)
        except ValueError as exc:
            raise ExampleError(str(exc)) from exc
        for warning in phantom_selection['avisos']:
            print('AVISO: ' + warning)
        print(f"Maniquí elegido: {phantom_selection['nombre']} ({'; '.join(phantom_selection['criterios'])}).")
    use_phantom = mesh in ('xcat', 'auto')
    if use_phantom:
        if ct_registration is not None:
            raise ExampleError('El registro TC pertenece a la malla propia.')
        selected = Path(phantom_selection['stl']) if phantom_selection else resources/'xcat_wholebody_body.stl'
    else:
        selected = choose(candidates, 'malla STL del paciente', local(mesh) if mesh not in (None, 'patient') else None, interactive, input_fn)
    selected = selected.resolve()
    if not selected.is_file():
        raise ExampleError(f'No existe la malla: {selected}')
    phantom_name = (phantom_selection['nombre'] if phantom_selection else 'XCAT50') if use_phantom else selected.stem
    previous = data.get('patient', {})
    # The registration defines units, axes and origin of the surface (CT LPS, mm).
    data['patient'] = {'type': 'mesh', 'mesh_path': str(selected), 'phantom_name': phantom_name,
                       'resolution_mm': previous.get('resolution_mm', 5), 'thickness_mm': previous.get('thickness_mm', 220),
                       **{k: previous[k] for k in ('mesh_max_edge_mm', 'mesh_refinement_roi_mm', 'mesh_max_faces') if k in previous}}
    data.pop('phantom', None)  # legacy blocks must not replace the selected STL
    geometry = data['geometry']
    if table_calibration is not None:
        geometry['table_calibration'] = str(Path(table_calibration).resolve())
    registration_file = None
    if not use_phantom:
        if ct_registration is not None:
            registration_file = Path(ct_registration).resolve()
        elif (folder/'registro_tc.json').is_file():
            registration_file = folder/'registro_tc.json'
    digest = sha256(selected.read_bytes()).hexdigest()
    sf = data.get('surface_factors', {})
    dataset = sf.get('dataset_directory')
    if dataset:
        directory = Path(dataset)
        absolute = directory.is_absolute()
        if not absolute:
            directory = config_path.parent/directory
        if not (directory/'metadata.json').is_file():
            parts = str(dataset).replace('\\','/').split('/')
            known = {'derived_azurion_hvl','derived_azurion_spekpy','derived_mrc200_nominal'}
            if not absolute and len(parts)>=3 and parts[-3:-1] in (['dermadose','data'], ['skindose_verifier','data']) and parts[-1] in known:
                directory = resources/parts[-1]
            if not (directory/'metadata.json').is_file():
                raise ExampleError(f'Falta metadata.json de las tablas espectrales: {directory}')
        sf['dataset_directory'] = str(directory.resolve())
    audit = dict(source_config=str(config_path), source_config_sha256=sha256(config_path.read_bytes()).hexdigest(),
                 rdsr=str(dicom), mesh=str(selected), mesh_sha256=digest,
                 mesh_choice=('phantom' if phantom_selection else 'xcat') if use_phantom else 'patient_stl',
                 phantom=phantom_name if use_phantom else None, phantom_selection=phantom_selection,
                 patient=patient_data,
                 registration_file=None if registration_file is None else str(registration_file),
                 pad_mm=None if pad_mm is None else float(pad_mm),
                 dataset_directory=sf.get('dataset_directory'))
    return data, audit


def _target_regions(dicom_path):
    """Target Region (DCM 123014) of the RDSR; used only to choose a target point."""
    import pydicom
    from dermadose.entrada.rdsr import descendants, concept
    values = set()
    for node in descendants(pydicom.dcmread(dicom_path, stop_before_pixels=True)):
        if concept(node) == ("DCM", "123014"):
            for code in getattr(node, "ConceptCodeSequence", []):
                values.add(str(getattr(code, "CodeMeaning", "")).strip())
    return sorted(v for v in values if v)


def _mesh_vertices_lps(mesh_path, metadata):
    from trimesh import load_mesh
    from dermadose.geometria.placement import mesh_vertices_lps
    mesh = load_mesh(mesh_path, process=False)
    if metadata.get('length_unit') != 'mm':
        raise ExampleError('La malla debe documentar length_unit = mm.')
    return mesh_vertices_lps(np.asarray(mesh.vertices), metadata.get('coordinate_system'))


def _back_region(vertices_lps, metadata) -> dict:
    """Espalda del maniquí en coordenadas de la malla (LPS): franja central entre hombros y ombligo."""
    v = np.asarray(vertices_lps, dtype=float)
    stature = float(v[:, 2].max() - v[:, 2].min())
    x_mid = .5*float(v[:, 0].min() + v[:, 0].max())
    shoulder = metadata.get('posterior_shoulder_midline_mm')
    z_top = float(shoulder[2]) if shoulder is not None else float(v[:, 2].max()) - .2*stature
    navel = metadata.get('navel_section')
    if isinstance(navel, str):
        import ast
        try:
            navel = ast.literal_eval(navel)
        except (ValueError, SyntaxError):
            navel = None
    z_low = float(navel['z_mm']) if isinstance(navel, dict) and navel.get('z_mm') is not None \
        else z_top - SHOULDER_TO_NAVEL_FRACTION*stature
    half = BACK_HALF_WIDTH_MM*min(1., stature/REFERENCE_STATURE_MM)
    return {'x_mid_mm': x_mid, 'half_width_mm': half, 'z_min_mm': z_low, 'z_max_mm': z_top,
            'definition': 'franja central de la espalda entre el ombligo y la parte superior de los hombros'}


def _in_region(vertices_lps, region) -> np.ndarray:
    v = np.asarray(vertices_lps, dtype=float)
    return ((np.abs(v[:, 0] - region['x_mid_mm']) <= region['half_width_mm'])
            & (v[:, 2] >= region['z_min_mm']) & (v[:, 2] <= region['z_max_mm']))


def place_patient(data, audit, events, *, interactive=False, input_fn=input, pad_mm=None,
                  shoulder_distance_mm=None, reference_event='kerma_weighted', allow_estimates=None, support_check=True,
                  manual_offset=None):
    """Resolve M_T<-C and the room reference (t_0, m_0) into ``data``; return the placement audit."""
    from dermadose.geometria.placement import (CHEST_BELOW_SHOULDERS_MM, estimate_ct_registration, estimate_room_reference,
                            pose_rotation, select_target)
    from dermadose.geometria.reference_frames import (_settings, configure_table, mesh_arrays_lps, resolve_registration_pose,
                                   room_reference_state, support_adjustment)
    base = Path(audit['source_config']).parent
    geometry = data['geometry']
    if 'table_calibration' not in geometry:
        raise ExampleError('La colocación TC → tablero → isocentro requiere el perfil de la mesa '
                           '(geometry.table_calibration o --mesa).')
    table_geometry = deepcopy(geometry)
    configure_table(table_geometry, base)
    table = table_geometry['table_calibration']
    geometry['table_calibration'] = deepcopy(table)
    if allow_estimates is None:
        allow_estimates = research_policy(data).get('allow_research_assumptions') is True
    mesh_path = Path(audit['mesh'])
    metadata = read_json(mesh_path.with_suffix('.json'))
    readings = table.get('radimetrics', {}).get('other_readings_mm', {})
    estimates = []

    def require_estimates(what):
        if not allow_estimates:
            raise ExampleError(f'Falta {what} y la configuración no admite estimaciones de investigación '
                               '(research_policy.allow_research_assumptions o --permitir-estimaciones).')

    def mattress():
        nonlocal pad_mm
        # Never asked at run time: the mattress belongs to the equipment profile
        # (table.mattress_mm, its unloaded thickness; under the patient it is MATTRESS_LOADED_FRACTION of it);
        # --espesor-colchoneta-mm only overrides it for one run.
        source = 'explicit'
        if pad_mm is None and readings.get('colchoneta_bajo_carga') is not None:
            pad_mm, source = float(readings['colchoneta_bajo_carga']), 'equipment_profile_loaded_mattress'
        if pad_mm is None and readings.get('anchura_del_colchon') is not None:
            pad_mm = MATTRESS_LOADED_FRACTION*float(readings['anchura_del_colchon'])
            source = 'rigid_mattress_full_thickness'
        if pad_mm is None or not math.isfinite(float(pad_mm)) or float(pad_mm) < 0:
            raise ExampleError('Falta el espesor de la colchoneta en el perfil del equipo: añada '
                               'table.mattress_mm (espesor sin carga, en mm; 0 sin colchoneta) o use '
                               '--espesor-colchoneta-mm.')
        return float(pad_mm), source

    def shoulders():
        if shoulder_distance_mm is not None:
            return float(shoulder_distance_mm), 'explicit'
        if readings.get('shoulder_to_head') is not None:
            return float(readings['shoulder_to_head']), 'equipment_profile'
        return DEFAULT_SHOULDER_DISTANCE_MM, 'default_research_assumption'


    cache = {}

    def vertices_lps():
        if 'vertices' not in cache:  # large STL: load only when an estimate needs it
            cache['vertices'] = _mesh_vertices_lps(mesh_path, metadata)
        return cache['vertices']

    regions = _target_regions(audit['rdsr'])
    rotation, pose = pose_rotation(events, data.get('_profile', {}).get('default_posture'))
    # 1. M_T<-C ------------------------------------------------------------------
    if audit['mesh_choice'] == 'patient_stl' and audit.get('registration_file'):
        registration = _settings(audit['registration_file'], base, 'ct_registration')
        registration = resolve_registration_pose(registration, events, interactive=interactive, input_fn=input_fn)
        placement_status = 'explicit'
    elif audit['mesh_choice'] == 'phantom':
        # Maniquí: hombros a shoulders_from_head_edge_mm del borde de cabecera (300 mm por defecto),
        # centrado lateral y apoyado en la colchoneta por el punto más posterior de la espalda.
        require_estimates('la colocación del maniquí en el tablero')
        pad, pad_source = mattress()
        ct = vertices_lps()
        vt = ct @ rotation.T                        # ejes del tablero, origen arbitrario
        x_mid = .5*(vt[:, 0].min() + vt[:, 0].max())
        head_first = float((rotation @ np.array([0., 0., 1.]))[2]) > 0
        region = _back_region(ct, metadata)
        back = vt[_in_region(ct, region)]
        if not len(back):
            raise ExampleError('El maniquí no tiene piel en la región de la espalda para apoyarlo en la colchoneta.')
        y_low = float(back[:, 1].max())             # y del tablero hacia abajo: punto más posterior de la espalda
        shoulder = metadata.get('posterior_shoulder_midline_mm')
        if head_first and shoulder is not None:
            # Parte superior de los hombros (línea media posterior) a la distancia del perfil del borde de cabecera.
            distance, distance_source = shoulders()
            end_z = float((rotation @ np.asarray(shoulder, dtype=float))[2])
            head_z = -distance
            definition, where = 'shoulder_top_lateral_centre_posterior_back', \
                f'Parte superior de los hombros a {distance:g} mm del borde de cabecera del tablero.'
        else:
            # Pies primero (o maniquí sin hombros documentados): el extremo más próximo a la cabecera, en el borde.
            distance, distance_source = None, None
            end_z, head_z = float(vt[:, 2].max()), 0.
            definition, where = 'body_end_lateral_centre_posterior_back', \
                ('Vértice de la cabeza' if head_first else 'Extremo de los pies') + ' en el borde de cabecera del tablero.'
        anchor_t_coords = np.array([x_mid, y_low, end_z])
        anchor = rotation.T @ anchor_t_coords
        registration = {'mesh_sha256': audit['mesh_sha256'], 'anchor_ct_lps_mm': anchor.tolist(),
                        'anchor_table_mm': [0., -pad, head_z], 'rotation_table_from_ct': rotation.tolist(),
                        'anchor_definition': definition,
                        'support_region_ct': region,
                        'status': 'estimated_phantom_shoulders_from_head_edge' if distance is not None
                                  else 'estimated_phantom_end_at_table_edge',
                        'estimate': {'method': 'phantom_shoulders_from_head_edge', 'mattress_mm': pad,
                                     'mattress_source': pad_source, 'shoulder_distance_mm': distance,
                                     'shoulder_distance_source': distance_source,
                                     'head_first': head_first, 'intervention_pose': pose,
                                     'hypotheses': [f"Maniquí {audit.get('phantom')} de referencia, no la anatomía del paciente.",
                                                    where,
                                                    'Centrado lateralmente en el tablero (punto medio de su anchura).',
                                                    f"Apoyado en la colchoneta por el punto más posterior de la espalda "
                                                    f"(±{region['half_width_mm']:.0f} mm de la línea media, entre hombros y ombligo); "
                                                    "ni las manos ni los glúteos."]}}
        placement_status = registration['status']
        estimates.append(f"M_T<-C ({audit.get('phantom')})")
    elif audit['mesh_choice'] == 'xcat':
        require_estimates('el registro del XCAT en el tablero')
        pad, pad_source = mattress()
        distance, distance_source = shoulders()
        anchor = np.asarray(metadata['posterior_shoulder_midline_mm'], dtype=float)
        phantom = audit.get('phantom') or 'XCAT50'
        registration = {'mesh_sha256': audit['mesh_sha256'], 'anchor_ct_lps_mm': anchor.tolist(),
                        'anchor_table_mm': [0., -pad, -distance], 'rotation_table_from_ct': rotation.tolist(),
                        'anchor_definition': 'posterior_shoulder_midline', 'status': 'estimated_xcat_shoulder_anchor',
                        'estimate': {'method': 'xcat_posterior_shoulder_anchor', 'mattress_mm': pad,
                                     'mattress_source': pad_source, 'shoulder_distance_mm': distance,
                                     'shoulder_distance_source': distance_source, 'intervention_pose': pose,
                                     'hypotheses': [f'Maniquí {phantom} de referencia, no la anatomía del paciente.',
                                                    'Línea media centrada en el tablero.']}}
        placement_status = registration['status']
        estimates.append(f'M_T<-C ({phantom})')
    else:
        require_estimates('registro_tc.json')
        pad, pad_source = mattress()
        distance, distance_source = shoulders()
        target, info = select_target(vertices_lps(), metadata, regions)
        registration = estimate_ct_registration(
            vertices_lps(), target, rotation, mattress_mm=pad,
            target_distance_from_head_mm=distance + CHEST_BELOW_SHOULDERS_MM,
            mesh_sha256=audit['mesh_sha256'], target_info=info, pose_info=pose)
        registration['estimate'].update(mattress_source=pad_source, shoulder_distance_source=distance_source)
        placement_status = registration['status']
        estimates.append('M_T<-C')
    # 1b. Support: the back, not necessarily the anchor, rests on the mattress -----
    if 'support_adjustment' not in registration:
        if support_check:
            registration['support_adjustment'] = support_adjustment(
                registration, *mesh_arrays_lps(mesh_path, metadata.get('coordinate_system')))
        else:
            registration['support_adjustment'] = {'status': 'disabled_by_user', 'vertical_lift_mm': 0.}
    adjustment = registration['support_adjustment']
    if adjustment.get('status') in ('lifted', 'lowered'):
        lift = float(adjustment['vertical_lift_mm'])
        print(f"AVISO: la malla se {'elevó' if lift > 0 else 'bajó'} {abs(lift):.0f} mm para que la espalda apoye "
              f"en la colchoneta (con el anclaje quedaba {abs(lift):.0f} mm "
              f"{'por debajo' if lift > 0 else 'por encima'}). Use --sin-ajuste-apoyo para no corregirlo.")
    data['patient']['ct_registration'] = registration
    # 2. t_0, m_0 ----------------------------------------------------------------
    state = room_reference_state(table)
    if state == 'missing':
        require_estimates('la referencia tablero–isocentro (marcador)')
        target, info = select_target(vertices_lps(), metadata, regions, registration)
        reference = estimate_room_reference(registration, target, events, reference=reference_event, target_info=info)
        geometry['table_calibration']['reference'] = reference
        estimates.append('t0, m0')
        for warning in reference['estimate']['warnings']:
            print('AVISO: ' + warning)
    # 3. Desplazamiento manual del paciente sobre el tablero (visor interactivo) -------
    # Se aplica al final, después de estimar t_0 y m_0 si faltaban, para que el isocentro
    # no siga al paciente. Sin desplazamiento, el registro no cambia.
    if manual_offset is not None:
        from dermadose.geometria.reference_frames import manual_offset as _check_offset
        record = {k: float(manual_offset.get(k, 0.)) for k in ('lateral_mm', 'longitudinal_mm', 'rotation_deg')}
        if _check_offset({'manual_offset': record}) is not None:
            registration['manual_offset'] = record
            placement_status = 'manual_offset_' + placement_status
            print(f"AVISO: paciente desplazado sobre el tablero: lateral {record['lateral_mm']:+g} mm, "
                  f"longitudinal {record['longitudinal_mm']:+g} mm, giro {record['rotation_deg']:+g}°.")
    return dict(ct_to_table_status=placement_status, manual_offset=registration.get('manual_offset'),
                room_reference_status=room_reference_state(geometry['table_calibration']),
                estimated_links=estimates, target_regions_rdsr=regions, intervention_pose=pose,
                registration=registration, room_reference=geometry['table_calibration'].get('reference'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folder', type=Path, nargs='?')
    parser.add_argument('--examples-root', type=Path)
    for name in ('config','rdsr','mesh'):
        parser.add_argument('--'+name)
    parser.add_argument('--maniquies', type=Path, action='append', default=[],
                        help='Carpeta adicional de maniquíes (STL + JSON con bloque «maniqui»); '
                             'se usa con --mesh auto')
    parser.add_argument('--espesor-colchoneta-mm', type=float, help='Espesor efectivo de la colchoneta bajo carga')
    parser.add_argument('--distancia-hombros-mm', type=float,
                        help='TC sin registro o XCAT: distancia del borde de cabecera del tablero a los hombros '
                             '(300 mm por defecto). Los maniquíes ICRP van siempre con la cabeza en el borde')
    parser.add_argument('--evento-referencia', default='kerma_weighted',
                        help="Evento para estimar t0/m0 si no hay marcador: kerma_weighted (posición de trabajo, "
                             "por defecto), first, max_kerma o su número")
    parser.add_argument('--permitir-estimaciones', action='store_true',
                        help='Admitir estimaciones de colocación aunque el perfil no lo declare')
    parser.add_argument('--mesa', type=Path, help='Perfil JSON de la mesa de la sala')
    parser.add_argument('--registro-tc', type=Path, help='Registro JSON del TC de este caso en el tablero')
    parser.add_argument('--sin-ajuste-apoyo', action='store_true',
                        help='No elevar ni bajar la malla para apoyar la espalda en la colchoneta (reproduce cálculos anteriores)')
    parser.add_argument('--dispersion-fuera-campo', action='store_true',
                        help='Repartir la retrodispersión con el núcleo calibrado con las tablas k_BS '
                             '(bordes del campo y piel vecina; docs/dispersion_fuera_campo.md)')
    parser.add_argument('--desplazamiento-lateral-mm', type=float, default=0.,
                        help='Desplazar el paciente sobre el tablero hacia su izquierda (+x del tablero), en mm')
    parser.add_argument('--desplazamiento-longitudinal-mm', type=float, default=0.,
                        help='Desplazar el paciente sobre el tablero hacia la cabecera, en mm')
    parser.add_argument('--giro-deg', type=float, default=0.,
                        help='Girar el paciente sobre el tablero alrededor del eje vertical, en grados '
                             '(positivo: la cabeza hacia la izquierda del tablero)')
    parser.add_argument('--visor-interactivo', action='store_true',
                        help='Abrir el visor 3D con un servidor local para mover al paciente sobre el tablero y recalcular')
    parser.add_argument('--puerto', type=int, default=0,
                        help='Puerto del visor interactivo (por defecto, uno libre)')
    parser.add_argument('--salida', type=Path,
                        help='Carpeta de resultados (por defecto, resultados/ dentro de la carpeta del caso)')
    parser.add_argument('--rapido', action='store_true',
                        help='Omitir el informe PDF por defecto (posiciones de prueba del visor interactivo; '
                             'el informe se genera al pedirlo)')
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument('--informe', dest='generar_informe', action='store_true', default=None,
                         help='Generar informe PDF, también en modo rápido')
    reports.add_argument('--sin-informe', dest='generar_informe', action='store_false',
                         help='No generar informe PDF')
    parser.add_argument('--sin-base', action='store_true',
                        help='No registrar el caso en la base SQLite (lo usan las variantes del visor interactivo)')
    parser.add_argument('--visor', action='store_true',
                        help='Generar también el visor 3D interactivo (mapa_3d_interactivo.html, hasta 70 MB)')
    parser.add_argument('--base', type=Path,
                        help='Base SQLite donde registrar el caso (por defecto, dermadose.sqlite junto a la carpeta del caso)')
    for flag in ('interactive','prepare-only','open-viewer'):
        parser.add_argument('--'+flag, action='store_true')
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    try:
        folder = args.folder
        if folder is None:
            if not args.examples_root or not args.interactive:
                raise ExampleError('Indique la carpeta del ejemplo.')
            number = input('Escribe el número del ejemplo (por ejemplo 01): ').strip()
            if not number.isdigit():
                raise ExampleError('El número del ejemplo debe contener solo dígitos.')
            folder = args.examples_root/('ejemplo'+number.zfill(2))
        data, audit = prepare_example(folder, config=args.config, rdsr=args.rdsr, mesh=args.mesh,
                                      interactive=args.interactive, table_calibration=args.mesa,
                                      ct_registration=args.registro_tc, pad_mm=args.espesor_colchoneta_mm,
                                      phantom_dirs=args.maniquies)
        from dermadose.entrada.config import Equipment
        from dermadose.entrada.rdsr import read_rdsr
        from dermadose.entrada.research_policy import prepare_events
        from dermadose.entrada.missing_data import fill_srp
        from dermadose.calculo.engine import normalize
        destination = args.salida.resolve() if args.salida else folder.resolve()/'resultados'
        destination.mkdir(parents=True, exist_ok=True)
        events = read_rdsr(Path(audit['rdsr'])).events
        try:
            placement = place_patient(data, audit, events, interactive=args.interactive,
                                      pad_mm=args.espesor_colchoneta_mm, shoulder_distance_mm=args.distancia_hombros_mm,
                                      reference_event=args.evento_referencia,
                                      allow_estimates=True if args.permitir_estimaciones else None,
                                      support_check=not args.sin_ajuste_apoyo, 
                                      manual_offset=dict(lateral_mm=args.desplazamiento_lateral_mm,
                                                         longitudinal_mm=args.desplazamiento_longitudinal_mm,
                                                         rotation_deg=args.giro_deg))
        except (ValueError, OSError) as exc:
            audit.update(registration_status='insufficient_information', registration_note=str(exc))
            escribir_json(destination/AUDITORIA/'seleccion_entrada.json', audit)
            raise
        audit['placement'] = placement
        audit['registration_status'] = 'estimated' if placement['estimated_links'] else 'explicit'
        audit['registration_note'] = ('Cadena TC → tablero → isocentro medida/explícita.' if not placement['estimated_links']
                                      else 'Eslabones estimados: ' + ', '.join(placement['estimated_links'])
                                      + '. Resultado de investigación; la colocación no está calibrada.')
        base = Path(audit['source_config']).parent
        if args.dispersion_fuera_campo:
            # Enciende el núcleo y conserva las opciones del perfil (margin_mm, grid_mm, length_cm),
            # también cuando el perfil lo declara como objeto con "enabled": false.
            kernel = data.get('scatter_kernel')
            data['scatter_kernel'] = {**(kernel if isinstance(kernel, dict) else {}), 'enabled': True}
        equipment = Equipment.from_dict(data, base_directory=base)
        evidence = equipment.registered_frames.evidence
        geometry_check = evidence.get('ct_slice_geometry')
        if geometry_check:
            print(f"Geometría TC verificada: {geometry_check['slice_count']} cortes, residual máximo "
                  f"{geometry_check['max_position_residual_mm']:.3f} mm.")
        if evidence.get('frame_of_reference_status') == 'uid_ambiguous_slice_grid_consistent':
            print('Aviso: UID DICOM distintos; rejilla geométrica coherente. Identidad del paciente no verificada.')
        pose = placement['intervention_pose']
        print(f"Postura RDSR: {pose.get('position') or 'no determinada'} ({pose.get('status', 'sin datos')}).")
        print(f"TC → tablero: {placement['ct_to_table_status']}. Tablero → isocentro: {placement['room_reference_status']}.")
        prepared = prepare_events(fill_srp(events, equipment), equipment)
        from dermadose.entrada.research_policy import omit_negligible_invalid
        prepared, omitted = omit_negligible_invalid(prepared, equipment)
        for item in omitted:
            print(f"Aviso: evento {item['event_index']} omitido: {item['reason']}.")
        normalized = tuple(normalize(event, equipment) for event in prepared)
        for event in normalized:
            equipment.validate_event(event, 'skin_dose')
            equipment.registered_frames.table_origin_i(event)  # S must cover every table move
        audit['table_coordinate_conversions'] = [
            dict(event_index=index, **event.original['table_coordinate_conversion'])
            for index, event in enumerate(normalized, 1)
            if 'table_coordinate_conversion' in event.original]
        # Persist the resolved table/registration inputs so paths in the original
        # configuration are independent of the output directory.
        effective = escribir_json(destination/AUDITORIA/'configuracion_efectiva.json', equipment.raw)
        escribir_json(destination/AUDITORIA/'seleccion_entrada.json', audit)
        for label, key in [('RDSR','rdsr'),('Configuración','source_config'),('Malla','mesh')]:
            print(label+': '+audit[key])
        if args.prepare_only:
            return 0
        from dermadose.cli import run
        result = run(Path(audit['rdsr']), effective, 'skin_dose', destination,
                     viewer=args.visor or args.open_viewer or args.visor_interactivo,
                     database=None if args.sin_base else (args.base or folder.resolve().parent/'dermadose.sqlite'),
                     quick=args.rapido, generate_report=args.generar_informe)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if args.visor_interactivo:
            from dermadose.visor_servidor import serve
            typed = {str(args.folder), str(folder)}
            return serve(folder, destination, [a for a in raw_argv if a not in typed], port=args.puerto)
        if args.open_viewer:
            import webbrowser
            webbrowser.open((destination/'mapa_3d_interactivo.html').as_uri())
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(f'ERROR CONTROLADO: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
