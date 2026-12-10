"""Backscatter kernel: calibration against the k_BS tables and behaviour on a flat water surface."""
from dataclasses import replace
import csv
import json
from pathlib import Path

import numpy as np
import pytest

from dermadose.entrada.config import Equipment
from dermadose.domain import InputError
from dermadose.calculo.engine import calculate
from dermadose.entrada.profile import to_internal
from dermadose.entrada.rdsr import read_rdsr
from dermadose.haz.scatter_kernel import fit_length, inside_fraction, parse_settings
from dermadose.estudios.synthetic import make_synthetic_rdsr

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/'dermadose/data'
SKIN_DEPTH_MM = 600.  # source to the flat surface of equipo_benmakhlouf_investigacion.json at 0°/0°


def curves(directory):
    meta = json.loads((directory/'metadata.json').read_text())
    rows = list(csv.DictReader((directory/meta['tables']['clinical']['file']).open()))
    groups = {}
    for row in rows:
        key = (row['inherent_al_mm'], row['kvp'], row['added_cu_mm'])
        groups.setdefault(key, []).append((float(row['field_side_cm']), float(row['k_bs'])))
    return {key: np.array(sorted(values)) for key, values in groups.items()}


@pytest.mark.parametrize('dataset', ['benmakhlouf_2011', 'derived_azurion_spekpy'])
def test_exponential_kernel_reproduces_every_tabulated_k_bs_curve(dataset):
    for key, curve in curves(DATA/dataset).items():
        fit = fit_length(curve[:, 0], curve[:, 1])
        assert fit['max_relative_residual'] < 0.005, key
        assert 1.5 < fit['length_cm'] < 7., key


def test_inside_fraction_matches_closed_forms():
    # Disc of radius R: 1 − exp(−R/λ); very large field: whole kernel.
    assert inside_fraction(30., 30., 40., circular=True) == pytest.approx(1 - np.exp(-0.75), rel=1e-6)
    assert inside_fraction(1e5, 1e5, 40.) == pytest.approx(1., rel=1e-6)
    # A square holds more of the kernel than its inscribed disc and less than its circumscribed one.
    square = inside_fraction(50., 50., 40.)
    assert 1 - np.exp(-50/40) < square < 1 - np.exp(-50*np.sqrt(2)/40)


@pytest.mark.parametrize('spec,expected', [(None, None), (False, None), ({'enabled': False}, None),
                                           (True, 100.), ({'margin_mm': 60}, 60.)])
def test_settings_default_off_and_margin(spec, expected):
    raw = {} if spec is None else {'scatter_kernel': spec}
    settings = parse_settings(raw)
    assert (settings is None) == (expected is None)
    if settings is not None:
        assert settings.margin_mm == expected


@pytest.mark.parametrize('spec', [{'shape': 'gaussian'}, {'margin_mm': -1}, {'length_cm': 0}, {'radius': 3}, 'yes'])
def test_invalid_settings_are_rejected(spec):
    with pytest.raises(InputError, match='scatter_kernel'):
        parse_settings({'scatter_kernel': spec})


@pytest.fixture(scope='module')
def flat(tmp_path_factory):
    cfg = json.loads((ROOT/'tests/data/equipos_internos/equipo_benmakhlouf_investigacion.json').read_text())
    cfg['patient']['resolution_mm'] = 2.5
    event = read_rdsr(make_synthetic_rdsr(tmp_path_factory.mktemp('k')/'s.dcm')).events[0]
    detector_side = 100.*event.sid_mm/SKIN_DEPTH_MM  # 10 cm × 10 cm on the skin
    event = replace(event, primary_deg=0., secondary_deg=0., primary_end_deg=None, secondary_end_deg=None,
                    table_mm=(0., 0., 0.), field_width_mm=detector_side, field_height_mm=detector_side,
                    field_shape='rectangular', kvp=80., filtration_mm_cu=0.3)
    off = calculate([event], Equipment.from_dict(cfg, base_directory=ROOT/'tests/data/equipos_internos'), 'skin_dose', detailed=False)
    on = calculate([event], Equipment.from_dict({**cfg, 'scatter_kernel': True}, base_directory=ROOT/'tests/data/equipos_internos'),
                   'skin_dose', detailed=False)
    return cfg, event, off, on


def nearest(points, x, y):
    return int(np.argmin(np.hypot(points[:, 0] - x, points[:, 1] - y)))


def test_flat_field_centre_keeps_the_table_value(flat):
    _, _, off, on = flat
    centre = nearest(off.surface.points_mm, 0., 0.)
    # Only the inverse-square fall-off of the primary across the field separates them.
    assert on.total_gy[centre] == pytest.approx(off.total_gy[centre], rel=3e-3)
    sample = on.summary['events'][0]['scatter_kernel_per_sample'][0]
    assert sample['k_bs_reference'] == pytest.approx(1.438)
    assert sample['length_fit']['length_cm'] == pytest.approx(4.11, abs=0.02)


def test_flat_field_edge_falls_and_scatter_reaches_outside(flat):
    _, _, off, on = flat
    points = on.surface.points_mm
    centre = on.total_gy[nearest(points, 0., 0.)]
    edge = on.total_gy[nearest(points, 48.75, 0.)]/centre
    corner = on.total_gy[nearest(points, 48.75, 48.75)]/centre
    assert 0.84 < edge < 0.90          # analytic value at the edge: 0.864
    assert 0.75 < corner < 0.83        # analytic value at the corner: 0.790
    outside = [on.total_gy[nearest(points, 50. + d, 0.)]/centre for d in (10., 20., 40., 60.)]
    assert off.total_gy[nearest(points, 60., 0.)] == 0.
    assert all(a > b > 0 for a, b in zip(outside, outside[1:]))
    assert outside[3] == pytest.approx(0.014, abs=0.003)  # 6 cm outside: 1.4 % of the centre dose
    assert on.total_gy[nearest(points, 160., 0.)] == 0.  # beyond the 100 mm margin


def test_kernel_only_changes_the_skin_dose_stage(flat):
    cfg, event, _, _ = flat
    for stage in ('free_air', 'calibrated_air'):
        a = calculate([event], Equipment.from_dict(cfg, base_directory=ROOT/'tests/data/equipos_internos'), stage, detailed=False)
        b = calculate([event], Equipment.from_dict({**cfg, 'scatter_kernel': True}, base_directory=ROOT/'tests/data/equipos_internos'),
                      stage, detailed=False)
        np.testing.assert_array_equal(a.total_gy, b.total_gy)
        assert b.summary['scatter_kernel'] is None


def test_summary_reports_the_kernel_and_its_assumption(flat):
    _, _, off, on = flat
    assert off.summary['scatter_kernel'] is None
    kernel = on.summary['scatter_kernel']
    assert kernel['shape'] == 'exponential_over_r' and kernel['max_fit_relative_residual'] < 0.005
    assert any('núcleo exp' in text for text in on.summary['assumptions'])
    assert any('núcleo de retrodispersión' in text for text in on.summary['uncertainty']['unquantified_components'])


def test_constant_bsf_needs_a_declared_length(tmp_path):
    data = json.loads((DATA/'equipo_sintetico.json').read_text())
    data['scatter_kernel'] = True
    events = read_rdsr(make_synthetic_rdsr(tmp_path/'s.dcm')).events
    with pytest.raises(InputError, match='length_cm'):
        calculate(events, Equipment.from_dict(data, base_directory=DATA), 'skin_dose', detailed=False)
    data['scatter_kernel'] = {'length_cm': 4.}
    result = calculate(events, Equipment.from_dict(data, base_directory=DATA), 'skin_dose', detailed=False)
    assert result.summary['scatter_kernel']['length_cm_range'] == [4., 4.]


from perfiles_prueba import completo


def test_profile_switch_reaches_the_engine():
    internal = to_internal(completo({'dosimetry': {'surface_factors': 'benmakhlouf_2011', 'scatter_kernel': True}}), ROOT)
    assert internal['scatter_kernel'] is True
    assert 'scatter_kernel' not in to_internal(completo({}), ROOT)
