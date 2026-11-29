"""Beam hardening by the table: spectral ratio of B*f, table integrity, configuration rules and engine wiring.

The generator is tested with a stand-in spectrum generator with a known analytic attenuation, so these
tests check the plumbing and the algebra (normalisation, ratio, implied transmission). They do not check
SpekPy's spectra: generate a real table and compare it with the configured transmission in the report.
"""
import json
import math
from pathlib import Path

import numpy as np
import pytest

from skindose_verifier import hardening
from skindose_verifier.config import Equipment
from skindose_verifier.domain import InputError
from skindose_verifier.engine import calculate, normalize
from skindose_verifier.geometry import project
from skindose_verifier.hardening import HardeningModel
from skindose_verifier.rdsr import read_rdsr
from skindose_verifier.spectral import integrate_spectrum
from skindose_verifier.synthetic import make_synthetic_rdsr
from skindose_verifier.surface_factors import benmakhlouf_2011

ROOT = Path(__file__).resolve().parents[1]
SLOPE, DECAY, T_EQ = .02, .01, 1.0   # exactly linear in the two-node test axis


def fake_spectrum(kvp, total_al_mm, cu_mm, *, anode_angle_deg, dk_kev):
    """Known attenuation: mu_Al(E) = 0.81 (30/E)^2.8 per mm, kerma-weighted with a constant mu_en/rho."""
    e = np.arange(20.+dk_kev/2, kvp, dk_kev)
    mu_al = .81*(30./e)**2.8
    phi = np.exp(-e/40.)*np.exp(-mu_al*total_al_mm)*np.exp(-.5*cu_mm*(30./e)**2.5)
    return e, phi, np.full(e.shape, .03), {}


def manual_table(**changes):
    axes = {"kvp": [10., 200.], "filtration_mm_cu": [0., 5.], "base_al_mm": [2., 6.], "field_side_cm": [1., 100.],
            "extra_al_mm": [0., 10.]}
    extra = np.array(axes["extra_al_mm"])
    ratio = np.broadcast_to(1.+SLOPE*extra, (2, 2, 2, 2, 2)).copy()
    transmission = np.broadcast_to(1.-DECAY*extra, (2, 2, 2, 2, 2)).copy()
    table = {"schema_version": hardening.SCHEMA_VERSION, "identifier": "HARDENING-TEST", "axes": axes,
             "grids": {"bf_ratio": ratio.tolist(), "kerma_transmission": transmission.tolist()},
             "audit": {"grid_sha256": {"bf_ratio": hardening._grid_sha256(ratio),
                                       "kerma_transmission": hardening._grid_sha256(transmission)}, "anode_angle_deg": 12.}}
    table.update(changes)
    return table


def block(tmp_path, table=None, name="endurecimiento.json", **changes):
    path = tmp_path/name
    path.write_text(json.dumps(table or manual_table()), encoding="utf-8")
    return {"table": str(path), "equivalent_al_mm": T_EQ, "equivalent_al_source": "documentación de la mesa (prueba)", **changes}


@pytest.fixture
def setup(tmp_path):
    cfg = json.loads((ROOT/"examples/equipo_benmakhlouf_investigacion.json").read_text(encoding="utf-8"))
    events = read_rdsr(make_synthetic_rdsr(tmp_path/"synthetic.dcm", event_count=5)).events
    return cfg, events


def test_generator_matches_a_direct_evaluation_and_is_normalised(monkeypatch):
    monkeypatch.setattr(hardening, "generate_spectrum", fake_spectrum)
    kvps, cu, sides, base, extra = [60., 100.], [0., .3], [10., 20.], [4., 4.5], [0., 1., 2.]
    table = hardening.generate_table(kvps, cu, sides, base, extra, anode_angle_deg=12., dk_kev=.5)
    ratio, transmission = np.asarray(table["grids"]["bf_ratio"]), np.asarray(table["grids"]["kerma_transmission"])
    assert table["audit"]["measured"] is False
    np.testing.assert_array_equal(ratio[..., 0], 1.)
    np.testing.assert_array_equal(transmission[..., 0], 1.)
    i, j, k, n, m = 1, 1, 1, 0, 2        # 100 kV, 0.3 mm Cu, 4.5 mm Al, 10 cm, +2 mm Al
    e0, p0, mu0, _ = fake_spectrum(100., 4.5, .3, anode_angle_deg=12., dk_kev=.5)
    e1, p1, mu1, _ = fake_spectrum(100., 6.5, .3, anode_angle_deg=12., dk_kev=.5)
    expected_t = np.sum(e1*p1*mu1)/np.sum(e0*p0*mu0)
    expected_r = (integrate_spectrum(e1, p1, mu1, 10., bin_width_kev=.5)["combined_factor"]
                  / integrate_spectrum(e0, p0, mu0, 10., bin_width_kev=.5)["combined_factor"])
    assert transmission[i, j, k, n, m] == pytest.approx(expected_t, rel=1e-12)
    assert ratio[i, j, k, n, m] == pytest.approx(expected_r, rel=1e-12)
    assert np.all(np.diff(transmission, axis=-1) < 0), "more aluminium must transmit less"
    assert np.any(ratio[..., 1:] != 1.), "the hardened beam must change B*f"


def test_generator_requires_the_no_extra_aluminium_node():
    with pytest.raises(InputError, match="incluir 0"):
        hardening.generate_table([60., 100.], [0., .3], [10., 20.], [4., 4.5], [1., 2.], anode_angle_deg=12.)


def test_extra_aluminium_follows_the_slab_path_and_is_capped_like_the_angular_model(tmp_path):
    model = HardeningModel.from_config(block(tmp_path))
    np.testing.assert_allclose(model.extra_al_mm([0., 60.]), [T_EQ, T_EQ/math.cos(math.radians(60.))])
    assert model.extra_al_mm(89.) == pytest.approx(model.extra_al_mm(80.))
    ratio, transmission = model.evaluate(kvp=80., filtration_mm_cu=1., base_al_mm=4., field_side_cm=[10., 20.], table_angle_deg=[0., 60.])
    np.testing.assert_allclose(ratio, 1.+SLOPE*np.array([T_EQ, 2.*T_EQ]))
    np.testing.assert_allclose(transmission, 1.-DECAY*np.array([T_EQ, 2.*T_EQ]))


def test_the_aluminium_equivalent_is_never_assumed(tmp_path):
    for key in ("equivalent_al_mm", "equivalent_al_source", "table"):
        partial = {k: v for k, v in block(tmp_path).items() if k != key}
        with pytest.raises(InputError, match="no se supone|obligatorio|falta"):
            HardeningModel.from_config(partial)
    with pytest.raises(InputError, match="obligatorios"):
        HardeningModel.from_config(block(tmp_path, equivalent_al_mm=0.))
    with pytest.raises(InputError, match="claves admitidas"):
        HardeningModel.from_config({**block(tmp_path), "default": 1.})


def test_table_integrity_normalisation_and_domain_are_enforced(tmp_path):
    tampered = manual_table()
    tampered["grids"]["bf_ratio"][0][0][0][0][1] = 1.5
    with pytest.raises(InputError, match="suma de comprobación"):
        HardeningModel.from_config(block(tmp_path, tampered))
    bad = manual_table()
    shifted = np.asarray(bad["grids"]["bf_ratio"])*1.1
    bad["grids"]["bf_ratio"] = shifted.tolist()
    bad["audit"]["grid_sha256"]["bf_ratio"] = hardening._grid_sha256(shifted)
    with pytest.raises(InputError, match="no vale 1"):
        HardeningModel.from_config(block(tmp_path, bad, "b.json"))
    model = HardeningModel.from_config(block(tmp_path, name="c.json", equivalent_al_mm=3.))
    with pytest.raises(InputError, match="no se extrapola"):
        model.evaluate(kvp=80., filtration_mm_cu=1., base_al_mm=4., field_side_cm=10., table_angle_deg=75.)   # 3/cos75° = 11.6 mm > 10
    with pytest.raises(InputError, match="no se extrapola"):
        model.evaluate(kvp=80., filtration_mm_cu=1., base_al_mm=9., field_side_cm=10., table_angle_deg=0.)


def test_configuration_rules(setup, tmp_path):
    cfg, _ = setup
    cfg["table_hardening"] = block(tmp_path)
    equipment = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    assert any("expected_anode_angle_deg" in w for w in equipment.warnings)
    cfg["surface_factors"] = {**cfg["surface_factors"], "expected_anode_angle_deg": 11.}
    with pytest.raises(InputError):      # the published tables carry no spectra, so the provider refuses the declared angle
        Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    no_provider = json.loads((ROOT/"examples/equipo_benmakhlouf_investigacion.json").read_text(encoding="utf-8"))
    no_provider["table_hardening"] = block(tmp_path, name="d.json")
    del no_provider["surface_factors"]
    no_provider["factors"].update({"bsf": {"provenance": "p", "identifier": "BSF", "value": 1.3},
                                   "f_skin": {"provenance": "p", "identifier": "F", "value": 1.05}})
    with pytest.raises(InputError, match="requiere surface_factors"):
        Equipment.from_dict(no_provider, base_directory=ROOT/"examples")


def test_hardening_scales_only_table_cells_and_only_the_skin_dose_stage(setup, tmp_path):
    cfg, events = setup
    plain = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    cfg["table_hardening"] = block(tmp_path)
    hard = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    event = normalize(events[0], plain)
    base = calculate([event], plain, "skin_dose", detailed=False)
    harder = calculate([event], hard, "skin_dose", detailed=False)
    geo = project(event, plain, base.surface)
    crossing = geo.visible_mask & geo.table_intersection_mask & (base.total_gy > 0)
    free = geo.visible_mask & ~geo.table_intersection_mask & (base.total_gy > 0)
    assert crossing.sum() > 5, "the test needs rays that cross the table"
    expected = 1.+SLOPE*T_EQ/np.cos(np.radians(np.minimum(geo.table_angle_deg[crossing], hardening.ANGLE_CAP_DEG)))
    np.testing.assert_allclose(harder.total_gy[crossing]/base.total_gy[crossing], expected, rtol=1e-9)
    np.testing.assert_array_equal(harder.total_gy[free], base.total_gy[free])
    summary = harder.summary
    assert summary["table_hardening"]["identifier"] == "TABLE-HARDENING-SPEKPY-EQ13"
    assert base.summary["table_hardening"] is None
    assert any("endurecimiento" in item for item in summary["uncertainty"]["unquantified_components"])
    report = json.dumps(summary["events"][0])
    assert "table_hardening_bf" in report and "table_transmission_implied_by_spectrum" in report
    for stage in ("free_air", "calibrated_air"):
        np.testing.assert_array_equal(calculate([event], hard, stage, detailed=False).total_gy,
                                      calculate([event], plain, stage, detailed=False).total_gy)
