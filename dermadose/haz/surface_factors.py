"""Versioned water-surface factor providers; data, interpolation and dose separate."""
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
import csv
import hashlib
import io
import json
import math

import numpy as np

from dermadose.domain import InputError
from dermadose.entrada.rdsr import ALUMINIUM_FILTERS
from dermadose.haz.factor_tables import RectilinearFactorTable, FactorPair


class WaterSurfaceDataset:
    """Read the published CSV schema, also usable for future independent datasets.

    Alternate datasets must declare the same physical formalism, their own version,
    provenance, hashes and complete grids. They never overwrite published files.
    """
    def __init__(self, directory):
        self.directory = directory
        self.metadata = json.loads(directory.joinpath('metadata.json').read_text(encoding='utf-8'))
        m = self.metadata
        if (m.get('schema_version') != 1 or m.get('medium') != 'water' or
                m.get('formalism') != 'B_air_times_surface_water_air_ratio'):
            raise InputError('Dataset incompatible: se requiere B_air y cociente agua/aire superficial.')
        for key in ('dataset_id', 'version', 'source', 'quantities', 'geometry', 'units', 'tables', 'files_sha256'):
            if not m.get(key):
                raise InputError(f'Dataset: falta metadato {key}.')
        policy=m.get('interpolation_quantity','separate_factors')
        if policy not in ('separate_factors','combined_C'):
            raise InputError('Dataset: interpolation_quantity desconocida.')
        self.tables = {}
        for name in ('clinical', 'monoenergetic'):
            if name not in m['tables']:
                continue
            spec = m['tables'][name]
            expected_axes = ['kvp', 'added_cu_mm', 'field_side_cm'] if name == 'clinical' else ['energy_kev', 'field_side_cm']
            expected_groups = ['inherent_al_mm'] if name == 'clinical' else []
            if spec.get('axes') != expected_axes or spec.get('groups') != expected_groups:
                raise InputError(f'Dataset: esquema de ejes incompatible en {name}.')
            content = directory.joinpath(spec['file']).read_bytes()
            expected = m['files_sha256'].get(spec['file'])
            if hashlib.sha256(content).hexdigest() != expected:
                # Stay strict, but name the most frequent cause: a checkout that
                # converted the line endings of byte-exact data (see .gitattributes).
                alternatives = (content.replace(b'\r\n', b'\n'), content.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
                hint = (' Los bytes coinciden salvo los finales de línea: restaure el archivo sin conversión '
                        '(atributo -text en .gitattributes).'
                        if any(hashlib.sha256(x).hexdigest() == expected for x in alternatives) else '')
                raise InputError(f'Dataset alterado: SHA-256 incorrecto en {spec["file"]}.{hint}')
            rows = list(csv.DictReader(io.StringIO(content.decode('utf-8'))))
            if len(rows) != spec['rows']:
                raise InputError('Dataset: número de filas incoherente.')
            groups = {}
            for row in rows:
                key = tuple(float(row[g]) for g in expected_groups)
                groups.setdefault(key, []).append(row)
            self.tables[name] = {k: RectilinearFactorTable(v, expected_axes, interpolate_combined=policy=='combined_C') for k,v in groups.items()}

    def evaluate(self, kind, *, inherent_al_mm=None, **coordinates):
        key = () if kind == 'monoenergetic' else (inherent_al_mm,)
        if kind not in self.tables or key not in self.tables[kind]:
            raise InputError(f'{kind}: familia Al={inherent_al_mm} no tabulada; no se interpola entre familias Al.')
        result = self.tables[kind][key].evaluate(**coordinates)
        issues = sorted({r['quality_flag'] for r in result.audit['source_nodes'] if r.get('quality_flag')})
        spec = self.metadata['tables'][kind]
        return FactorPair(result.k_bs, result.k_f, {**result.audit,
            'dataset_id':self.metadata['dataset_id'], 'dataset_version':self.metadata['version'],
            'source':self.metadata['source'], 'table':spec['source_table'],
            'data_sha256':self.metadata['files_sha256'][spec['file']],
            'inherent_al_mm':inherent_al_mm, 'source_quality_flags':issues,
            'medium':'water', 'formalism':self.metadata['formalism'], 'clinical_validation':False})


@lru_cache(maxsize=1)
def benmakhlouf_2011():
    return WaterSurfaceDataset(files('dermadose').joinpath('data/benmakhlouf_2011'))


class EventSurfaceFactors:
    """Explicitly activated paired provider; incompatible legacy factors rejected."""
    def __init__(self, spec, dataset):
        self.spec = dict(spec)
        self.dataset = dataset
        allowed = {'provider', 'dataset_directory', 'inherent_al_mm', 'target', 'field_shape_policy',
                   'out_of_domain', 'incident_kerma_basis', 'quality_basis', 'provenance',
                   'allow_water_phantom_approximation', 'aluminium_policy', 'aluminium_interpolation',
                   'expected_anode_angle_deg', 'aluminium_fallback'}
        if set(spec)-allowed:
            raise InputError(f'Opciones de surface_factors desconocidas: {sorted(set(spec)-allowed)}.')
        if spec.get('target') != 'W':
            raise InputError('Tabla clínica: requiere target=W explícito.')
        try:
            al = float(spec['inherent_al_mm'])
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError('Declarar inherent_al_mm caracterizado; no se deduce del RDSR.') from exc
        self.aluminium_interpolation = spec.get('aluminium_interpolation', 'none')
        if self.aluminium_interpolation not in ('none', 'linear_between_families'):
            raise InputError('aluminium_interpolation inválida; usar none o linear_between_families.')
        if self._al_bracket(al) is None:
            raise InputError('Familia de filtración Al no tabulada; no se extrapola.')
        if 'expected_anode_angle_deg' in spec:
            angle = float(spec['expected_anode_angle_deg'])
            spectra = dataset.metadata.get('spectra', [])
            if not math.isfinite(angle) or not spectra or any(not math.isclose(float(a.get('anode_angle_deg', float('nan'))), angle, abs_tol=1e-8) for a in spectra):
                raise InputError('El ángulo anódico de las tablas no coincide con el perfil del tubo.')
        self.al = al
        self.aluminium_fallback = spec.get('aluminium_fallback', 'none')
        if self.aluminium_fallback not in ('none', 'nearest_family'):
            raise InputError('aluminium_fallback inválida; usar none o nearest_family.')
        self.aluminium_policy = spec.get('aluminium_policy', 'reject_additional')
        if self.aluminium_policy not in ('reject_additional', 'fixed_plus_event'):
            raise InputError('aluminium_policy inválida; usar reject_additional o fixed_plus_event.')
        if spec.get('out_of_domain', 'error') != 'error':
            raise InputError('La única política implementada fuera del dominio es error.')
        if spec.get('field_shape_policy', 'square_only') not in ('square_only', 'equal_area'):
            raise InputError('field_shape_policy debe ser square_only o equal_area.')
        if spec.get('incident_kerma_basis') != 'free_in_air_without_backscatter':
            raise InputError('Declarar kerma incidente free_in_air_without_backscatter para evitar doble conteo.')
        if spec.get('quality_basis') != 'event_kvp_filtration_proxy_at_surface' or not spec.get('provenance'):
            raise InputError('Declarar quality_basis y provenance: la calidad del evento es un proxy del espectro incidente superficial.')
        if spec.get('allow_water_phantom_approximation') is not True:
            raise InputError('Declarar allow_water_phantom_approximation=true para trasladar el fantoma al mapa.')

    def _families(self):
        return sorted(k[0] for k in self.dataset.tables.get('clinical', {}))

    def _al_bracket(self, al):
        """Tabulated family, or the two adjacent families when interpolation is enabled."""
        families = self._families()
        exact = next((a for a in families if math.isclose(a, al, abs_tol=1e-8, rel_tol=0)), None)
        if exact is not None:
            return ((exact, 1.),)
        if self.aluminium_interpolation != 'linear_between_families':
            return None
        lower = [a for a in families if a < al]
        upper = [a for a in families if a > al]
        if not lower or not upper:
            return None  # never extrapolate beyond the tabulated Al range
        a0, a1 = lower[-1], upper[0]
        w = (al - a0)/(a1 - a0)
        return ((a0, 1. - w), (a1, w))

    def _evaluate_al(self, al, **coordinates):
        try:
            return self._evaluate_al_strict(al, **coordinates)
        except InputError as exc:
            if self.aluminium_fallback != 'nearest_family':
                raise
            # Perfil genérico: la familia de Al más próxima que cubra la tensión, el cobre y el
            # campo del evento. Con cobre, C = B·f cambia menos de un 0,5 % entre 2,5 y 3,1 mm de Al.
            for family in sorted(self._families(), key=lambda a: (abs(a - al), a)):
                try:
                    r = self.dataset.evaluate('clinical', inherent_al_mm=family, **coordinates)
                except InputError:
                    continue
                return FactorPair(r.k_bs, r.k_f, {**r.audit, 'aluminium_fallback': {
                    'requested_al_mm': al, 'used_family_al_mm': family, 'reason': str(exc)}})
            raise

    def _evaluate_al_strict(self, al, **coordinates):
        bracket = self._al_bracket(al)
        if bracket is None:
            raise InputError(f'Al = {al:g} mm no tabulado; no se extrapola.')
        results = [(self.dataset.evaluate('clinical', inherent_al_mm=a, **coordinates), w) for a, w in bracket]
        if len(results) == 1:
            return results[0][0]
        (r0, w0), (r1, w1) = results
        # Same filter material: total Al is a physical axis; linear weights, audited.
        return FactorPair(w0*np.asarray(r0.k_bs) + w1*np.asarray(r1.k_bs),
                          w0*np.asarray(r0.k_f) + w1*np.asarray(r1.k_f),
                          {**r0.audit, 'inherent_al_mm': al,
                           'aluminium_interpolation': {'method': 'linear_between_families', 'requested_al_mm': al,
                                                       'families_mm': [a for a, _ in bracket],
                                                       'weights': [w for _, w in bracket]},
                           'source_nodes': r0.audit.get('source_nodes', []) + r1.audit.get('source_nodes', [])})

    def evaluate_event(self, event, field_area_cm2):
        added_al = [part for part in event.original.get('filter_stack', [])
                    if (part['material_scheme'], part['material_code']) in ALUMINIUM_FILTERS
                    and part['selected_mm'] > 0]
        selected_al = self.al
        if self.aluminium_policy == 'fixed_plus_event':
            if event.quality.get('filtration_mm_cu') == 'missing_filter_information' or event.filtration_mm_cu is None:
                raise InputError(f'Evento {event.uid}: filtración desconocida; no se supone cero.')
            selected_al += sum(float(part['selected_mm']) for part in added_al)
            if self._al_bracket(selected_al) is None and self.aluminium_fallback != 'nearest_family':
                hint = ('' if self.aluminium_interpolation == 'linear_between_families' else
                        ' Declare aluminium_interpolation=linear_between_families para interpolar entre familias.')
                raise InputError(f'Evento {event.uid}: Al fijo + añadido = {selected_al:g} mm no tabulado; '
                                 f'no se extrapola.{hint}')
        if added_al and self.aluminium_policy == 'reject_additional':
            raise InputError(f'Evento {event.uid}: el RDSR declara filtración adicional de Al; '
                             'no se puede equiparar a la familia de Al inherente de Benmakhlouf.')
        square = (event.field_shape or 'rectangular') == 'rectangular' and math.isclose(
            event.field_width_mm, event.field_height_mm, rel_tol=1e-9, abs_tol=1e-9)
        policy = self.spec.get('field_shape_policy', 'square_only')
        if not square and policy == 'square_only':
            raise InputError(f'Evento {event.uid}: campo no cuadrado (rectangular o circular); declarar equal_area si se acepta esa aproximación.')
        # Mantener consultas vectoriales para varios elementos, pero convertir una
        # consulta unitaria a escalar para conservar la API histórica del proveedor.
        area = np.asarray(field_area_cm2, dtype=float)
        if area.size == 1:
            area = float(area.reshape(-1)[0])
        try:
            result = self._evaluate_al(selected_al, kvp=event.kvp,
                added_cu_mm=event.filtration_mm_cu, field_side_cm=np.sqrt(area))
        except InputError as exc:
            raise InputError(f'Evento {event.uid}: {exc}') from exc
        return FactorPair(result.k_bs, result.k_f, {**result.audit,
            'event_uid':event.uid, 'configuration':self.spec,
            'aluminium_mapping': {'policy': self.aluminium_policy, 'interpolation': self.aluminium_interpolation,
                                  'fixed_al_mm': self.al,
                                  'event_added_al_mm': sum(float(p['selected_mm']) for p in added_al),
                                  'selected_table_al_mm': selected_al},
            'field_mapping':'square_side_at_local_axial_depth' if square else 'equal_area_square_at_local_axial_depth',
            'approximations':[
                'Water phantom central-axis factors applied locally to patient surface; no anatomical transport.',
                'Normal-incidence tables reused without an obliquity correction or field-edge scatter model.',
                '100 cm FSD reference reused at modeled distance; inverse-square correction remains separate.',
                'Event kVp/Al/Cu used as spectral proxy; scalar table transmission does not model spectral hardening.'
            ] + ([] if square else ['Rectangular field replaced by equal-area square; not validated by source.'])})


class HVLSurfaceFactors:
    """k_BS y k_f de la tabla 3 de Benmakhlouf et al. (2011) buscados por CHR y lado del campo.

    La CHR de cada evento sale de las CHR medidas del tubo (``hvl_measured``), interpoladas en kVp
    y Cu. Para cada lado tabulado, los factores se interpolan linealmente en la CHR (los haces de
    la tabla con la misma CHR se promedian); entre lados, linealmente en el lado. Así la tabla
    sirve para cualquier filtrado cuya CHR esté en su rango (1,78–12,48 mm Al), aunque su Al y su
    Cu no coincidan con los haces tabulados. Fuera de ese rango de CHR no se extrapola; el lado
    del campo se acota a los tabulados (5–35 cm) y se anota.
    """
    def __init__(self, spec, dataset):
        from dermadose.haz.table_attenuation import MeasuredHVLTable
        allowed = {'provider', 'inherent_al_mm', 'hvl_measured', 'provenance', 'target', 'field_shape_policy',
                   'out_of_domain', 'incident_kerma_basis', 'quality_basis', 'allow_water_phantom_approximation',
                   'aluminium_policy'}
        if set(spec) - allowed:
            raise InputError(f'Opciones de surface_factors desconocidas: {sorted(set(spec)-allowed)}.')
        self.spec = dict(spec)
        self.dataset = dataset
        self.hvl = MeasuredHVLTable(spec.get('hvl_measured'))
        spec3 = dataset.metadata['tables']['clinical']
        content = dataset.directory.joinpath(spec3['file']).read_bytes()
        rows = list(csv.DictReader(io.StringIO(content.decode('utf-8'))))
        self.data_sha256 = dataset.metadata['files_sha256'][spec3['file']]
        self.sides = sorted({float(r['field_side_cm']) for r in rows})
        self.curves = {}
        for side in self.sides:
            by_hvl = {}
            for r in rows:
                if float(r['field_side_cm']) == side:
                    by_hvl.setdefault(float(r['hvl1_mm_al']), []).append((float(r['k_bs']), float(r['k_f'])))
            h = np.array(sorted(by_hvl))
            self.curves[side] = (h, np.array([np.mean([v[0] for v in by_hvl[x]]) for x in h]),
                                 np.array([np.mean([v[1] for v in by_hvl[x]]) for x in h]))
        self.hvl_range = (max(c[0][0] for c in self.curves.values()), min(c[0][-1] for c in self.curves.values()))

    def factors(self, hvl_mm_al, side_cm):
        side = np.clip(np.asarray(side_cm, dtype=float), self.sides[0], self.sides[-1])
        kb = np.array([np.interp(hvl_mm_al, c[0], c[1]) for c in (self.curves[s] for s in self.sides)])
        kf = np.array([np.interp(hvl_mm_al, c[0], c[2]) for c in (self.curves[s] for s in self.sides)])
        return np.interp(side, self.sides, kb), np.interp(side, self.sides, kf)

    def evaluate_event(self, event, field_area_cm2):
        if event.filtration_mm_cu is None or event.quality.get('filtration_mm_cu') == 'missing_filter_information':
            raise InputError(f'Evento {event.uid}: filtración desconocida; no se supone cero.')
        try:
            hvl = self.hvl.at(event.kvp, event.filtration_mm_cu)
        except InputError as exc:
            raise InputError(f'Evento {event.uid}: {exc}') from exc
        lo, hi = self.hvl_range
        if not lo - 1e-9 <= hvl <= hi + 1e-9:
            raise InputError(f'Evento {event.uid}: CHR {hvl:.2f} mm Al fuera de la tabla 3 de Benmakhlouf '
                             f'({lo:g}–{hi:g} mm Al); no se extrapola.')
        area = np.asarray(field_area_cm2, dtype=float)
        side = np.sqrt(area)
        kb, kf = self.factors(hvl, side)
        clamped = bool(np.any((side < self.sides[0]) | (side > self.sides[-1])))
        if area.size == 1:
            kb, kf = float(np.ravel(kb)[0]), float(np.ravel(kf)[0])
        return FactorPair(kb, kf, {
            'dataset_id': self.dataset.metadata['dataset_id'], 'dataset_version': self.dataset.metadata['version'],
            'source': self.dataset.metadata['source'], 'table': self.dataset.metadata['tables']['clinical']['source_table'],
            'data_sha256': self.data_sha256, 'lookup': 'hvl_and_field_side',
            'event_uid': event.uid, 'hvl_mm_al': hvl, 'hvl_source': 'beam.hvl_measured (kVp y Cu del evento)',
            'hvl_extrapolated_in_kvp': self.hvl.extrapolated(event.kvp, event.filtration_mm_cu),
            'field_side_clamped_to_table': clamped, 'configuration': {k: v for k, v in self.spec.items() if k != 'hvl_measured'},
            'source_nodes': [], 'source_quality_flags': [], 'medium': 'water',
            'formalism': self.dataset.metadata['formalism'], 'clinical_validation': False,
            'approximations': [
                'Tabla 3 de Benmakhlouf buscada por CHR: haces con la misma CHR y distinto espectro se tratan igual.',
                'Water phantom central-axis factors applied locally to patient surface; no anatomical transport.',
                'Rectangular field replaced by equal-area square.']})


class ManualSurfaceFactors:
    """B y f constantes, introducidos a mano en el perfil (default_factors)."""
    accepts_unknown_beam = True

    class _NoDataset:
        tables: dict = {}

        def __init__(self, provenance):
            self.metadata = {'dataset_id': 'default_factors', 'version': 'perfil', 'source': provenance,
                             'medium': 'water', 'formalism': 'B_air_times_surface_water_air_ratio',
                             'clinical_validation': False}

    def __init__(self, spec, reason=None):
        try:
            self.k_bs, self.k_f = float(spec['k_bs']), float(spec['k_f'])
        except (KeyError, TypeError, ValueError) as exc:
            raise InputError('Factores por defecto: faltan la retrodispersión y la conversión aire–agua.') from exc
        if not (math.isfinite(self.k_bs) and self.k_bs >= 1 and math.isfinite(self.k_f) and self.k_f > 0):
            raise InputError('Factores por defecto: retrodispersión o conversión aire–agua no válidas.')
        self.reason = reason or spec.get('reason') or 'factores por defecto del perfil'
        self.dataset = self._NoDataset(spec.get('provenance') or 'factores por defecto del perfil')

    def evaluate_event(self, event, field_area_cm2, reason=None):
        area = np.asarray(field_area_cm2, dtype=float)
        shape = () if area.size == 1 else area.shape
        kb, kf = (np.full(shape, v) if shape else v for v in (self.k_bs, self.k_f))
        return FactorPair(kb, kf, {
            'dataset_id': 'default_factors', 'status': 'default_factors', 'event_uid': event.uid,
            'default_factors': {'k_bs': self.k_bs, 'k_f': self.k_f, 'reason': reason or self.reason},
            'source_nodes': [], 'source_quality_flags': [], 'medium': 'water', 'clinical_validation': False,
            'approximations': ['Factores constantes: no dependen de la calidad del haz ni del tamaño del campo.']})


class SurfaceFactorsWithDefault:
    """Proveedor caracterizado que recurre a los factores por defecto en los eventos que no puede evaluar."""
    accepts_unknown_beam = True

    def __init__(self, provider, manual):
        self.provider, self.manual, self.dataset = provider, manual, provider.dataset

    def evaluate_event(self, event, field_area_cm2):
        if event.kvp is None or event.filtration_mm_cu is None:
            return self.manual.evaluate_event(event, field_area_cm2, 'sin kVp o filtración en el RDSR')
        try:
            return self.provider.evaluate_event(event, field_area_cm2)
        except InputError as exc:
            return self.manual.evaluate_event(event, field_area_cm2, str(exc).removeprefix(f'Evento {event.uid}: '))


def beam_specification(surface_factors):
    """Datos del haz (Al fijo y tablas de CHR). Con factores manuales, los del bloque caracterizado, si lo hay."""
    sf = surface_factors or {}
    return (sf.get('characterized') or {}) if sf.get('provider') == 'manual' else sf


def make_event_provider(spec, *, base_directory=Path('.')):
    if not isinstance(spec, dict):
        raise InputError('surface_factors debe ser un objeto de configuración.')
    if spec.get('provider') == 'manual':
        return ManualSurfaceFactors(spec)
    if 'default_factors' in spec:
        rest = {k: v for k, v in spec.items() if k != 'default_factors'}
        manual = ManualSurfaceFactors(spec['default_factors'], 'fuera del dominio de las tablas')
        try:
            provider = make_event_provider(rest, base_directory=base_directory)
        except InputError as exc:
            manual = ManualSurfaceFactors(spec['default_factors'], str(exc))
            manual.fallback_note = ('Retrodispersión y conversión aire–agua: se usan los factores por defecto en todos '
                                    f'los eventos ({exc})')
            return manual
        spec.update(rest)   # rutas ya resueltas
        return SurfaceFactorsWithDefault(provider, manual)
    if spec.get('provider') == 'benmakhlouf_2011_hvl':
        return HVLSurfaceFactors(spec, benmakhlouf_2011())
    if spec.get('provider') == 'benmakhlouf_2011':
        if 'dataset_directory' in spec:
            raise InputError('Los datos publicados no se sustituyen; utilizar provider=tabulated_water para datos propios.')
        dataset = benmakhlouf_2011()
    elif spec.get('provider') == 'tabulated_water':
        if not spec.get('dataset_directory'):
            raise InputError('Dataset propio: falta dataset_directory.')
        directory = Path(spec['dataset_directory'])
        if not directory.is_absolute():
            directory = base_directory/directory
        spec['dataset_directory'] = str(directory.resolve())
        dataset = WaterSurfaceDataset(directory)
    else:
        raise InputError('Proveedor de factores superficiales desconocido.')
    return EventSurfaceFactors(spec, dataset)
