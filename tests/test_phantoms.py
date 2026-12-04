import json
from pathlib import Path

import numpy as np
import pytest

from skindose_verifier.domain import InputError
from skindose_verifier.phantoms import (Patient, age_group, arms_position, load_library, parse_age,
                                        select_phantom, write_scaled_phantom, _read_stl)

# Adult males of Bayer's table (G.COM.RI.11.2016.0811), arms down, plus one with arms up.
LIB = [dict(id=f"M{m}", description="", sex="M", age_group="adult", height_cm=176, mass_kg=m, diameter_cm=d,
            arms="down", reference=(m == 73), mesh="x.stl")
       for m, d in ((58, 23), (67, 25), (73, 27), (86, 33), (104, 35))]
LIB += [dict(id="F64", description="", sex="F", age_group="adult", height_cm=163, mass_kg=64, diameter_cm=25,
             arms="down", reference=True, mesh="x.stl"),
        dict(id="M73up", description="", sex="M", age_group="adult", height_cm=176, mass_kg=73, diameter_cm=27,
             arms="up", reference=True, mesh="x.stl"),
        dict(id="C8", description="", sex="neutral", age_group="8y", height_cm=113, mass_kg=21, diameter_cm=21,
             arms="down", reference=True, mesh="x.stl")]


def test_age_groups_and_dicom_age():
    assert parse_age("045Y") == 45 and parse_age("006M") == 0.5 and parse_age("bad") is None
    assert [age_group(a) for a in (None, 0.1, 1, 3, 7, 11, 14, 15, 60)] == \
        ["adult", "newborn", "infant", "4y", "8y", "12y", "12y", "adult", "adult"]


def test_arms_rules():
    assert arms_position("")[0] == "down"
    assert arms_position("CHEST ANGIO")[0] == "up"
    assert arms_position("PCI coronaria")[0] == "down"
    assert arms_position("NEURO HEAD")[0] == "down"
    assert arms_position("abdomen, brazos arriba")[0] == "up"


def test_weight_selection_after_scaling_to_height():
    # 180 cm: scale 180/176; scaled masses 58*1.07, 67*1.07, ... ; 80 kg is closest to 73*1.0697 = 78.1
    sel = select_phantom(Patient(sex="M", height_cm=180, weight_kg=80), LIB)
    assert sel["phantom"]["id"] == "M73" and sel["scale"] == pytest.approx(180/176)
    assert sel["scaled_value"] == pytest.approx(73*(180/176)**3)


def test_tie_takes_the_smaller_phantom():
    w = (67 + 73)/2
    assert select_phantom(Patient(sex="M", height_cm=176, weight_kg=w), LIB)["phantom"]["id"] == "M67"


def test_diameter_when_no_weight_and_reference_otherwise():
    sel = select_phantom(Patient(sex="M", height_cm=176, diameter_cm=32), LIB)
    assert sel["phantom"]["id"] == "M86" and sel["quantity"] == "diameter_cm"
    ref = select_phantom(Patient(sex="F"), LIB)
    assert ref["phantom"]["id"] == "F64" and ref["scale"] == 1.0
    assert select_phantom(Patient(age_years=8.5, height_cm=120, weight_kg=25), LIB)["phantom"]["id"] == "C8"
    up = select_phantom(Patient(sex="M", description="THORAX"), LIB)
    assert up["phantom"]["id"] == "M73up"
    with pytest.raises(InputError, match="no tiene fantomas"):
        select_phantom(Patient(age_years=1), LIB)


def test_bundled_library_and_scaled_mesh(tmp_path):
    lib = load_library()
    sel = select_phantom(Patient(sex="M", height_cm=165, weight_kg=60), lib)
    assert sel["phantom"]["id"] == "XCAT50_M" and sel["scale"] == pytest.approx(165/176.4)
    out = write_scaled_phantom(sel, tmp_path)
    tri, src = _read_stl(out), _read_stl(Path(sel["phantom"]["mesh"]))
    assert np.allclose(tri, src*sel["scale"], atol=1e-3)
    meta = json.loads(out.with_suffix(".json").read_text(encoding="utf8"))
    src_meta = json.loads(Path(sel["phantom"]["mesh"]).with_suffix(".json").read_text(encoding="utf8"))
    assert np.allclose(meta["posterior_shoulder_midline_mm"],
                       np.asarray(src_meta["posterior_shoulder_midline_mm"])*sel["scale"])
    assert meta["phantom_selection"]["phantom_id"] == "XCAT50_M"
