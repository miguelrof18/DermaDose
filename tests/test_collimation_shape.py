import json, math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from dermadose.entrada.config import Equipment
from dermadose.domain import InputError, IrradiationEvent
from dermadose.calculo.engine import calculate, normalize
from dermadose.geometria.geometry import field_area_factor, field_shape

ROOT = Path(__file__).resolve().parents[1]


def _equipment(**geometry):
    cfg = json.loads((ROOT/"tests"/"data"/"equipos_internos"/"factores_sinteticos.json").read_text(encoding="utf8"))
    cfg["geometry"].update(geometry)
    cfg["patient"].update({"type": "plane", "resolution_mm": 1.0})
    return Equipment.from_dict(cfg, base_directory=ROOT/"tests"/"data"/"equipos_internos")


def _event(**kw):
    base = dict(uid="E1", plane="A", ka_r_gy=0.01, kvp=80., filtration_mm_cu=0.1, primary_deg=0., secondary_deg=0.,
                table_mm=(0., 0., 0.), table_system="isocenter", sid_mm=1000., sod_mm=750., srp_mm=600.,
                field_width_mm=200., field_height_mm=200.)
    base.update(kw)
    return IrradiationEvent(**base)


def test_profile_shape_and_default():
    rect = normalize(_event(), _equipment())
    assert rect.field_shape == "rectangular" and rect.quality["field_shape"] == "default_rectangular"
    circ = normalize(_event(), _equipment(collimation_shape="circular"))
    assert circ.field_shape == "circular" and circ.quality["field_shape"] == "from_equipment_configuration"
    assert field_area_factor(circ) == pytest.approx(math.pi/4)
    with pytest.raises(InputError):
        normalize(_event(), _equipment(collimation_shape="hexagonal"))


def test_rdsr_shape_wins_over_profile():
    ev = replace(_event(field_shape="circular"), quality={"field_shape": "from_rdsr_radiation_field_outline_ellipse"})
    out = normalize(ev, _equipment(collimation_shape="rectangular"))
    assert field_shape(out) == "circular"


def test_circular_field_irradiates_pi_over_four_of_the_square():
    eq_r, eq_c = _equipment(), _equipment(collimation_shape="circular")
    r = calculate([_event()], eq_r, "calibrated_air", detailed=False)
    c = calculate([_event()], eq_c, "calibrated_air", detailed=False)
    area = r.surface.area_mm2
    a_r = area[r.total_gy > 0].sum(); a_c = area[c.total_gy > 0].sum()
    assert a_c/a_r == pytest.approx(math.pi/4, rel=0.03)
    inside = c.total_gy > 0
    assert np.allclose(c.total_gy[inside], r.total_gy[inside])       # same dose where both irradiate
    assert c.summary["events"][0]["collimation_shape"] == "circular"
    assert any(a.startswith("Colimación circular") for a in c.summary["assumptions"])


def test_area_only_rdsr_gives_circle_diameter_for_circular_profile():
    area_m2 = 0.02
    side = math.sqrt(area_m2)*1000.
    ev = _event(field_width_mm=side, field_height_mm=side)
    ev = replace(ev, quality={"field_size": "square_equivalent_from_collimated_field_area"},
                 original={"collimated_field_area_m2": area_m2})
    out = normalize(ev, _equipment(collimation_shape="circular"))
    assert out.field_width_mm == pytest.approx(math.sqrt(4*area_m2/math.pi)*1000.)
    assert field_area_factor(out)*out.field_width_mm*out.field_height_mm/1e6 == pytest.approx(area_m2)
    assert out.quality["field_size"] == "circle_diameter_from_collimated_field_area"


def test_enhanced_rdsr_field_outline_sets_shape(tmp_path):
    import pydicom
    from pydicom.dataset import Dataset
    from pydicom.sequence import Sequence
    from dermadose.entrada.rdsr import concept, descendants, read_rdsr
    from dermadose.estudios.synthetic import make_synthetic_rdsr
    path = make_synthetic_rdsr(tmp_path/"s.dcm")
    ds = pydicom.dcmread(path)
    events = [n for n in descendants(ds) if concept(n) == ("DCM", "113706")]
    assert events
    for kind, event in zip(("ELLIPSE", "POLYGON"), events[:2]):
        code = Dataset(); code.CodeValue = "130517"; code.CodingSchemeDesignator = "DCM"; code.CodeMeaning = "Radiation Field Outline"
        node = Dataset(); node.RelationshipType = "CONTAINS"; node.ValueType = "SCOORD3D"
        node.ConceptNameCodeSequence = Sequence([code]); node.GraphicType = kind
        node.GraphicData = [0.]*(12 if kind == "ELLIPSE" else 15)
        event.ContentSequence.append(node)
    ds.save_as(tmp_path/"e.dcm")
    read = read_rdsr(tmp_path/"e.dcm").events
    assert read[0].field_shape == "circular"
    if len(events) > 1:
        assert read[1].field_shape == "rectangular"


def test_cache_distinguishes_square_and_circle_with_same_dimensions():
    equipment = _equipment()
    events = [_event(), _event(uid="E2", field_shape="circular")]
    cached = calculate(events, equipment, "calibrated_air", detailed=False)
    direct = calculate(events, equipment, "calibrated_air", cache_geometry=False, detailed=False)
    np.testing.assert_array_equal(cached.total_gy, direct.total_gy)
