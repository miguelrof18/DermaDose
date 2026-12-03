"""Synthetic cases with closed-form answers (no pydicom, no Trimesh).

Each expected value is written from the physical model, not from a previous
program run: inverse square from the focal spot, table transmission only for
rays through the board, and BSF*f_skin as constant factors of the synthetic
profile. A failure therefore means the code no longer implements the model.
"""
from copy import deepcopy
from dataclasses import replace
import json
import math
from pathlib import Path

import numpy as np
import pytest

from skindose_verifier.config import Equipment
from skindose_verifier.domain import InputError, IrradiationEvent
from skindose_verifier.engine import calculate
from skindose_verifier.geometry import beam_from_event, positioner_pose_rotation, project, event_slices
from skindose_verifier.patient import sample_patient
from skindose_verifier.reference_frames import RegisteredFrames

ROOT = Path(__file__).resolve().parents[1]
PROFILE = json.loads((ROOT/"config/factores_sinteticos.json").read_text(encoding="utf-8"))


def equipment(**patient):
    data = deepcopy(PROFILE)
    data["patient"].update(patient)
    return Equipment.from_dict(data, base_directory=ROOT/"config")


def event(uid="1.2.3.1", **changes):
    base = dict(uid=uid, plane="113622", mode="113613", ka_r_gy=0.010, kvp=80., filtration_mm_cu=0.1,
                primary_deg=0., secondary_deg=0., table_mm=(0., 0., 0.), table_system="isocenter",
                sid_mm=1100., sod_mm=700., srp_mm=550., field_width_mm=200., field_height_mm=200.,
                field_reference="detector")
    base.update(changes)
    return IrradiationEvent(**base)


def test_plane_inverse_square_every_irradiated_point():
    eq = equipment(resolution_mm=10)
    calc = calculate([event()], eq, "free_air")
    skin = calc.surface
    source = np.array([0., 0., -700.])
    hit = calc.total_gy > 0
    r = np.linalg.norm(skin.points_mm[hit] - source, axis=1)
    np.testing.assert_allclose(calc.total_gy[hit], 0.010*(550./r)**2, rtol=1e-12)
    # Field edge at the plane (z=-100, 600 mm from the focus): 200*600/1100 mm wide.
    half = 100.*600./1100.
    inside = (np.abs(skin.points_mm[:, 0]) <= half) & (np.abs(skin.points_mm[:, 1]) <= half)
    np.testing.assert_array_equal(hit, inside)


def test_stage_factors_multiply_exactly():
    eq = equipment(resolution_mm=10)
    free = calculate([event()], eq, "free_air").total_gy
    calibrated = calculate([event()], eq, "calibrated_air").total_gy
    skin = calculate([event()], eq, "skin_dose").total_gy
    hit = free > 0
    # Every ray to the plane at z=-100 crosses the table plane at z=-125.
    np.testing.assert_allclose(calibrated[hit], 0.8*free[hit], rtol=1e-12)
    np.testing.assert_allclose(skin[hit], 1.25*1.05*0.8*free[hit], rtol=1e-12)


def test_events_add_and_sweep_slices_conserve_kerma():
    eq = equipment(resolution_mm=10)
    one = calculate([event()], eq, "free_air").total_gy
    two = calculate([event(), event(uid="1.2.3.2")], eq, "free_air").total_gy
    np.testing.assert_allclose(two, 2*one, rtol=1e-12)
    with pytest.raises(InputError, match="repetido"):
        calculate([event(), event()], eq, "free_air")
    data = deepcopy(PROFILE)
    data.update(allow_uniform_sweep=True, sweep_samples=8)
    sweep = Equipment.from_dict(data, base_directory=ROOT/"config")
    pieces = event_slices(event(primary_deg=-10., primary_end_deg=10.), sweep)
    assert math.isclose(sum(p.ka_r_gy for p in pieces), 0.010, rel_tol=1e-12)


def test_units_reach_the_engine_in_mm_and_gy():
    """A cm geometry written as mm would move the plane outside the beam."""
    eq = equipment(resolution_mm=10)
    projection = project(event(), eq, sample_patient(eq.patient))
    assert projection.distance_mm[projection.visible_mask].min() == pytest.approx(600., abs=10.)
    np.testing.assert_allclose(projection.field_area_cm2[projection.visible_mask],
                               (200*600/1100)**2/100, rtol=1e-12)


def test_cylinder_symmetry_ap_and_lateral():
    """Circular cylinder: AP and both laterals at the same SOD give the same peak."""
    eq = equipment(type="ellipse", semi_axis_x_mm=150., semi_axis_z_mm=150., length_mm=400.,
                   resolution_mm=5., thickness_mm=300.)
    peaks = [calculate([event(primary_deg=a)], eq, "free_air").summary["psd_point_gy"] for a in (0., 90., -90.)]
    np.testing.assert_allclose(peaks, peaks[0], rtol=1e-9)


# --- Patient pose and the DICOM (patient-based) positioner angles --------------------------

def posed(pose, angle_reference=None, registered=True):
    """Beam geometry only; the registered chain is what turns the mesh by the pose."""
    data = deepcopy(PROFILE)
    data["geometry"]["table_coordinates"] = "legacy"
    if angle_reference is not None:
        data["geometry"]["positioner_angle_reference"] = angle_reference
    eq = Equipment.from_dict(data, base_directory=ROOT/"config")
    if registered:
        eq = replace(eq, registered_frames=RegisteredFrames(np.eye(4), np.zeros(3), np.zeros(3), np.eye(3), {}))
    return eq, (lambda **k: replace(event(**k), original={"intervention_patient_position": pose}))


def detector_offset(eq, ev):
    beam = beam_from_event(ev, eq)
    return beam.detector_mm - (beam.source_mm + beam.direction*ev.sod_mm)


def test_hfs_or_unknown_pose_keeps_profile_signs():
    for pose in (None, "HFS"):
        eq, ev = posed(pose)
        assert detector_offset(eq, ev(primary_deg=30.))[0] > 0      # +LAO: detector to the left (+x)
        np.testing.assert_array_equal(positioner_pose_rotation(ev(), eq.geometry, True)[0], np.eye(3))


def test_non_hfs_pose_requires_declared_angle_reference():
    eq, ev = posed("FFS")
    with pytest.raises(InputError, match="positioner_angle_reference"):
        beam_from_event(ev(primary_deg=30.), eq)


def test_ffs_patient_angles_mirror_room_left_right_and_head_feet():
    eq, ev = posed("FFS", "patient")
    hfs, ev_hfs = posed("HFS", "patient")
    lao = detector_offset(eq, ev(primary_deg=30.))
    assert lao[0] < 0  # patient's left is the room's right in feet-first supine
    np.testing.assert_allclose(lao, detector_offset(hfs, ev_hfs(primary_deg=30.))*[-1, 1, 1], atol=1e-9)
    cranial, cranial_hfs = detector_offset(eq, ev(secondary_deg=20.)), detector_offset(hfs, ev_hfs(secondary_deg=20.))
    assert np.sign(cranial[1]) == -np.sign(cranial_hfs[1]) != 0
    np.testing.assert_allclose(detector_offset(eq, ev()), detector_offset(hfs, ev_hfs()), atol=1e-9)


def test_prone_patient_angles_put_zero_degrees_on_the_anterior_side():
    eq, ev = posed("HFP", "patient")
    assert detector_offset(eq, ev())[2] < 0  # anterior of a prone patient faces the floor


def test_equipment_angle_reference_preserves_previous_behaviour():
    eq, ev = posed("FFS", "equipment")
    hfs, ev_hfs = posed("HFS")
    np.testing.assert_allclose(detector_offset(eq, ev(primary_deg=30., secondary_deg=-15.)),
                               detector_offset(hfs, ev_hfs(primary_deg=30., secondary_deg=-15.)), atol=0)


@pytest.mark.parametrize("pose", ["HFS", "FFS", "HFP", "FFP"])
def test_pose_rotations_are_proper(pose):
    eq, ev = posed(pose, "patient")
    q, _ = positioner_pose_rotation(ev(), eq.geometry, True)
    np.testing.assert_allclose(q.T @ q, np.eye(3), atol=1e-12)
    assert np.linalg.det(q) == pytest.approx(1.)


def test_legacy_model_frame_is_already_the_patient_frame():
    eq, ev = posed("FFS", registered=False)
    hfs, ev_hfs = posed("HFS", registered=False)
    np.testing.assert_array_equal(detector_offset(eq, ev(primary_deg=30.)), detector_offset(hfs, ev_hfs(primary_deg=30.)))
