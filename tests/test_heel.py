"""Calculated anode-heel profile: table integrity, orientation, double counting and engine wiring.

The table generator is tested with a stand-in SpekPy that has a known anisotropy, so these tests
check the algebra (inverse-square removal, normalisation, orientation) and the plumbing. They do
not check SpekPy's physics: run `python -m skindose_verifier.heel report` on a real table for that.
"""
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from skindose_verifier import heel
from skindose_verifier.config import Equipment
from skindose_verifier.domain import InputError
from skindose_verifier.engine import calculate, normalize
from skindose_verifier.geometry import project
from skindose_verifier.rdsr import read_rdsr
from skindose_verifier.synthetic import make_synthetic_rdsr

ROOT = Path(__file__).resolve().parents[1]
SLOPE = .5


def make_table(slope=SLOPE, constant=None):
    ac, tt = [-1., 0., 1.], [0., 1.]
    grid = np.empty((2, 2, 3, 2))
    for k, a in enumerate(ac):
        grid[:, :, k, :] = 1.+slope*a if constant is None else constant
    grid[:, :, 1, 0] = 1.
    table = {"schema_version": heel.SCHEMA_VERSION, "identifier": "HEEL-TEST",
             "axes": {"kvp": [10., 200.], "filtration_mm_cu": [0., 5.], "tan_ac": ac, "tan_t": tt},
             "grid": grid.tolist(), "audit": {"grid_sha256": heel._grid_sha256(grid)}}
    return table


def write(tmp_path, table, name="talon.json"):
    path = tmp_path/name
    path.write_text(json.dumps(table), encoding="utf-8")
    return path


def block(path, axis="field_x", sign=1):
    return {"table": str(path), "anode_cathode_axis": axis, "cathode_sign": sign,
            "orientation_source": "documentación del tubo (prueba)"}


@pytest.fixture
def setup(tmp_path):
    cfg = json.loads((ROOT/"examples/equipo_benmakhlouf_investigacion.json").read_text(encoding="utf-8"))
    events = read_rdsr(make_synthetic_rdsr(tmp_path/"synthetic.dcm", event_count=5)).events
    return cfg, events


def test_generator_removes_inverse_square_and_recovers_known_anisotropy(monkeypatch):
    """Stand-in SpekPy: fluence = 1/r^2 times a known angular factor, plus a kV-independent spectrum."""
    def angular(tan_ac):
        return 1.-.3*np.tanh(2.*tan_ac)

    class FakeSpek:
        def __init__(self, kvp, th, dk, targ, mu_data_source, physics, z, obli):
            self.kvp, self.z = kvp, z
            self.muen_air_data = types.SimpleNamespace(get_muen_over_rho_air=lambda e: np.full(np.shape(e), .03))

        def filter(self, material, thickness):
            return self

        def get_spectrum(self, x=0., y=0., z=None, edges=False, flu=True, diff=True):
            e = np.arange(20., self.kvp, 1.)
            r2 = x*x+y*y+z*z
            return e, np.exp(-e/40.)*(z*z/r2)*angular(x/z)

    fake = types.ModuleType("spekpy")
    fake.Spek, fake.__version__ = FakeSpek, "test"
    monkeypatch.setitem(sys.modules, "spekpy", fake)
    ac, tt = [-.2, -.1, 0., .1, .2], [0., .1]
    table = heel.generate_table([60., 100.], [0., .3], ac, tt, total_al_mm=4., anode_angle_deg=11.)
    grid = np.asarray(table["grid"])
    for k, a in enumerate(ac):
        np.testing.assert_allclose(grid[:, :, k, :], angular(a)/angular(0.), rtol=1e-12)
    assert table["audit"]["measured"] is False and table["audit"]["grid_sha256"] == heel._grid_sha256(grid)


def test_generation_refuses_axes_without_the_central_ray_and_existing_files(tmp_path):
    with pytest.raises(InputError, match="incluir 0"):
        heel.generate_table([60., 100.], [0., .3], [-.2, .2], [0., .1], total_al_mm=4., anode_angle_deg=11.)
    path = write(tmp_path, make_table())
    with pytest.raises(InputError, match="no se sobrescribe"):
        heel.write_table(path, make_table())


def test_orientation_axis_and_cathode_sign_are_applied(tmp_path):
    path = write(tmp_path, make_table())
    along_x = heel.HeelModel.from_config(block(path, "field_x", 1))
    flipped = heel.HeelModel.from_config(block(path, "field_x", -1))
    along_y = heel.HeelModel.from_config(block(path, "field_y", 1))
    args = dict(kvp=80., filtration_mm_cu=1.)
    assert float(along_x.evaluate(tan_field_x=.4, tan_field_y=0., **args)) == pytest.approx(1.+SLOPE*.4)
    assert float(flipped.evaluate(tan_field_x=.4, tan_field_y=0., **args)) == pytest.approx(1.-SLOPE*.4)
    assert float(along_y.evaluate(tan_field_x=0., tan_field_y=.4, **args)) == pytest.approx(1.+SLOPE*.4)
    # The transverse tangent only enters through |tan_t|, which this table does not vary.
    assert float(along_x.evaluate(tan_field_x=0., tan_field_y=-.3, **args)) == pytest.approx(1.)


def test_the_tube_orientation_is_never_assumed(tmp_path):
    path = write(tmp_path, make_table())
    for key in ("anode_cathode_axis", "cathode_sign", "orientation_source"):
        partial = {k: v for k, v in block(path).items() if k != key}
        with pytest.raises(InputError, match="no se supone"):
            heel.HeelModel.from_config(partial)
    with pytest.raises(InputError, match="claves admitidas"):
        heel.HeelModel.from_config({**block(path), "default_axis": "x"})
    with pytest.raises(InputError, match="inválida"):
        heel.HeelModel.from_config(block(path, "field_z"))


def test_table_integrity_and_domain_are_enforced(tmp_path):
    table = make_table()
    table["grid"][0][0][0][0] = 1.2
    with pytest.raises(InputError, match="suma de comprobación"):
        heel.HeelModel.from_config(block(write(tmp_path, table)))
    unnormalised = make_table()
    unnormalised["grid"] = (np.asarray(unnormalised["grid"])*1.1).tolist()
    unnormalised["audit"]["grid_sha256"] = heel._grid_sha256(np.asarray(unnormalised["grid"]))
    with pytest.raises(InputError, match="normalizado"):
        heel.HeelModel.from_config(block(write(tmp_path, unnormalised, "b.json")))
    model = heel.HeelModel.from_config(block(write(tmp_path, make_table(), "c.json")))
    with pytest.raises(InputError, match="no se extrapola"):
        model.evaluate(kvp=80., filtration_mm_cu=1., tan_field_x=1.5, tan_field_y=0.)
    with pytest.raises(InputError, match="no se extrapola"):
        model.evaluate(kvp=250., filtration_mm_cu=1., tan_field_x=0., tan_field_y=0.)


def test_heel_and_a_measured_beam_profile_are_not_counted_twice(setup, tmp_path):
    cfg, _ = setup
    cfg["tube_heel"] = block(write(tmp_path, make_table()))
    cfg["factors"]["beam_profile"] = {"provenance": "prueba", "identifier": "BP-TEST", "value": 1.0}
    with pytest.raises(InputError, match="doble conteo"):
        Equipment.from_dict(cfg, base_directory=ROOT/"examples")


def test_a_flat_table_leaves_the_map_unchanged_and_no_table_means_no_correction(setup, tmp_path):
    cfg, events = setup
    plain = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    assert plain.heel is None
    reference = calculate(events, plain, "skin_dose", detailed=False)
    assert reference.summary["tube_heel"] is None
    cfg["tube_heel"] = block(write(tmp_path, make_table(constant=1.)))
    flat = calculate(events, Equipment.from_dict(cfg, base_directory=ROOT/"examples"), "skin_dose", detailed=False)
    np.testing.assert_allclose(flat.total_gy, reference.total_gy, rtol=1e-12, atol=0)
    assert flat.summary["tube_heel"]["identifier"] == "HEEL-SPEKPY-OFFAXIS"
    assert any("talón" in item for item in flat.summary["uncertainty"]["unquantified_components"])
    assert "heel" in json.dumps(flat.summary["events"][0])


@pytest.mark.parametrize("axis, sign", [("field_x", 1), ("field_x", -1), ("field_y", 1)])
def test_engine_scales_each_cell_by_the_profile_at_its_own_angle(setup, tmp_path, axis, sign):
    """Single event, linear profile: dose ratio per cell = 1 + slope * (signed tangent along the declared axis)."""
    cfg, events = setup
    plain = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    cfg["tube_heel"] = block(write(tmp_path, make_table()), axis, sign)
    tilted = Equipment.from_dict(cfg, base_directory=ROOT/"examples")
    event = normalize(events[0], plain)
    base = calculate([event], plain, "skin_dose", detailed=False)
    with_heel = calculate([event], tilted, "skin_dose", detailed=False)
    geo = project(event, plain, base.surface)
    ref = geo.beam.reference_distance_mm
    fraction = geo.field_fraction_xy[:, 0 if axis == "field_x" else 1]
    width = event.field_width_mm if axis == "field_x" else event.field_height_mm
    tangent = np.clip(fraction, -1., 1.)*width/(2*ref)
    lit = geo.visible_mask & (base.total_gy > 0)
    assert lit.sum() > 10
    np.testing.assert_allclose(with_heel.total_gy[lit]/base.total_gy[lit], 1.+SLOPE*sign*tangent[lit], rtol=1e-9)
    assert np.all(with_heel.total_gy[~lit] == base.total_gy[~lit])
    assert np.ptp(tangent[lit]) > 0.01, "the test needs a field that spans a range of angles"
