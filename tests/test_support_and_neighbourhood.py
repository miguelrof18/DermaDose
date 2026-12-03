"""Support of the back on the mattress and the 1 cm² neighbourhood PSD."""
import math

import numpy as np
import pytest
import trimesh

from skindose_verifier.config import Equipment
from skindose_verifier.domain import InputError
from skindose_verifier.metrics import neighbourhood_psd
from skindose_verifier.patient import SkinSurface
from skindose_verifier.reference_frames import (MAX_SUPPORT_SHIFT_MM, SUPPORT_TOLERANCE_MM, ct_to_table,
                                                support_adjustment)

from test_registered_geometry import case, estimated_reference


def box_lps(back_y=110.):
    """Trunk-like box in CT LPS whose most posterior face is y = back_y."""
    mesh = trimesh.creation.box(extents=[300, 200, 600])
    mesh.apply_translation([0, back_y - 100, -300])
    return np.asarray(mesh.vertices, float), np.asarray(mesh.faces, np.int64)


def registration(anchor_y, mattress=39.):
    return {"anchor_ct_lps_mm": [0., anchor_y, -100.], "anchor_table_mm": [0., -mattress, -400.],
            "rotation_table_from_ct": np.eye(3).tolist()}


def back_height_in_table(reg, vertices):
    transform, _ = ct_to_table(reg)
    return float((vertices @ transform[:3, :3].T + transform[:3, 3])[:, 1].max())


def test_anchor_on_the_back_needs_no_support_correction():
    vertices, faces = box_lps()
    reg = registration(110.)
    adjustment = support_adjustment(reg, vertices, faces)
    assert adjustment["status"] == "within_tolerance" and adjustment["vertical_lift_mm"] == 0.
    assert back_height_in_table({**reg, "support_adjustment": adjustment}, vertices) == pytest.approx(-39.)


def test_back_more_posterior_than_anchor_is_lifted_onto_the_mattress():
    vertices, faces = box_lps()
    reg = registration(60.)                      # anchor 50 mm anterior to the resting back
    assert back_height_in_table(reg, vertices) == pytest.approx(11.)   # 11 mm inside the board
    adjustment = support_adjustment(reg, vertices, faces)
    assert adjustment["status"] == "lifted"
    assert adjustment["vertical_lift_mm"] == pytest.approx(50.)
    assert adjustment["area_below_tabletop_cm2"] > 0
    assert back_height_in_table({**reg, "support_adjustment": adjustment}, vertices) == pytest.approx(-39.)


def test_floating_back_is_lowered_and_small_offsets_are_kept():
    vertices, faces = box_lps()
    lowered = support_adjustment(registration(130.), vertices, faces)
    assert lowered["status"] == "lowered" and lowered["vertical_lift_mm"] == pytest.approx(-20.)
    kept = support_adjustment(registration(110. - SUPPORT_TOLERANCE_MM + 1), vertices, faces)
    assert kept["status"] == "within_tolerance"


def test_isolated_faces_below_the_back_do_not_move_the_patient():
    vertices, faces = box_lps()
    # A 4 mm² sliver 30 mm behind the back (an artefact at the edge of the CT).
    spike = np.array([[0., 140., -300.], [2., 140., -300.], [0., 140., -296.]])
    vertices = np.vstack([vertices, spike])
    faces = np.vstack([faces, [len(vertices) - 3, len(vertices) - 2, len(vertices) - 1]])
    adjustment = support_adjustment(registration(110.), vertices, faces)
    assert adjustment["status"] == "within_tolerance"
    assert adjustment["max_face_depth_below_mattress_top_mm"] == pytest.approx(30.)


def test_implausible_support_shift_is_a_registration_error():
    vertices, faces = box_lps()
    with pytest.raises(InputError, match="del registro"):
        support_adjustment(registration(110. - MAX_SUPPORT_SHIFT_MM - 20), vertices, faces)


def test_fiducial_registration_is_not_adjusted():
    vertices, faces = box_lps()
    fiducials = {"fiducials_ct_lps_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0]],
                 "fiducials_table_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0]]}
    assert support_adjustment(fiducials, vertices, faces)["status"] == "not_applicable_without_anchor"


def test_equipment_applies_and_records_the_support_and_can_disable_it(tmp_path):
    data, _ = case(tmp_path)
    data["geometry"]["table_calibration"]["reference"] = estimated_reference()
    # The test box's back is y = 110 in the CT; mark the anchor 30 mm anterior to it.
    data["patient"]["ct_registration"]["anchor_ct_lps_mm"] = [20, 80, -140]
    evidence = Equipment.from_dict(data).registered_frames.evidence
    assert evidence["support_adjustment"]["status"] == "lifted"
    assert evidence["support_adjustment"]["vertical_lift_mm"] == pytest.approx(30.)
    assert evidence["support_vertical_lift_mm"] == pytest.approx(30.)
    back = np.array([20., 110., -360., 1.])
    assert (np.asarray(evidence["M_T_from_C"]) @ back)[1] == pytest.approx(-35.)
    data["patient"]["support_adjustment"] = False
    disabled = Equipment.from_dict(data).registered_frames.evidence
    assert disabled["support_adjustment"]["status"] == "disabled"
    assert (np.asarray(disabled["M_T_from_C"]) @ back)[1] == pytest.approx(-5.)


# ---------------------------------------------------------------------- 1 cm² neighbourhood
def plane(step, slivers=False, size=60.):
    """Triangulated square in z = 0; with ``slivers`` the cells are split into long thin triangles."""
    n = int(round(size/step))
    xs = np.linspace(-size/2, size/2, n + 1)
    if slivers:
        ys = np.linspace(-size/2, size/2, 4*n + 1)
    else:
        ys = xs
    grid = np.array([[x, y, 0.] for y in ys for x in xs])
    nx = len(xs)
    faces = []
    for j in range(len(ys) - 1):
        for i in range(nx - 1):
            a, b, c, d = j*nx + i, j*nx + i + 1, (j + 1)*nx + i + 1, (j + 1)*nx + i
            faces += [[a, b, c], [a, c, d]]
    return trimesh.Trimesh(vertices=grid, faces=np.array(faces), process=False)


def surface_of(mesh):
    tri = mesh.vertices[mesh.faces]
    area = .5*np.linalg.norm(np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0]), axis=1)
    normals = np.tile([0., 0., 1.], (len(tri), 1))
    return SkinSurface(tri.mean(1), normals, area, (len(tri),), (np.array([]), np.array([])), ("", ""), "mesh", mesh)


@pytest.mark.parametrize("step, slivers", [(1., False), (3., False), (1.5, True)])
def test_uniform_dose_gives_the_dose_and_one_square_centimetre(step, slivers):
    surface = surface_of(plane(step, slivers))
    result = neighbourhood_psd(surface, np.full(len(surface.points_mm), 2.))
    assert result["dose_gy"] == pytest.approx(2.)
    assert 90. <= result["sampled_area_mm2"] <= 110.


@pytest.mark.parametrize("step, slivers", [(.7, False), (2., False), (1., True)])
def test_gaussian_spot_matches_the_analytic_disc_mean(step, slivers):
    sigma, radius = 6., math.sqrt(100./math.pi)
    surface = surface_of(plane(step, slivers))
    r2 = np.sum(surface.points_mm[:, :2]**2, axis=1)
    result = neighbourhood_psd(surface, np.exp(-r2/(2*sigma**2)))
    analytic = 2*sigma**2*(1 - math.exp(-radius**2/(2*sigma**2)))/radius**2
    assert result["dose_gy"] == pytest.approx(analytic, rel=.02)
    assert np.linalg.norm(result["patient_point_mm"][:2]) < 2*step


def test_hot_plateau_on_a_fine_mesh_is_not_discarded():
    # The previous centroid-path disc collected ~2/3 of the area on fine meshes and was rejected.
    surface = surface_of(plane(.8))
    dose = np.where(np.sum(surface.points_mm[:, :2]**2, axis=1) < 20.**2, 1., .2)
    result = neighbourhood_psd(surface, dose)
    assert result["dose_gy"] == pytest.approx(1.)


def test_disc_does_not_jump_between_surfaces_that_only_touch_in_space():
    upper = plane(1.)
    lower = plane(1.)
    lower.apply_translation([0., 0., -3.])     # 3 mm away, never connected
    joined = trimesh.Trimesh(vertices=np.vstack([upper.vertices, lower.vertices]),
                             faces=np.vstack([upper.faces, lower.faces + len(upper.vertices)]), process=False)
    surface = surface_of(joined)
    dose = np.r_[np.full(len(upper.faces), 1.), np.zeros(len(lower.faces))]
    result = neighbourhood_psd(surface, dose)
    assert result["dose_gy"] == pytest.approx(1.)
    assert 90. <= result["sampled_area_mm2"] <= 110.
