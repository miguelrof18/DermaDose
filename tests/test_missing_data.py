"""Valores por defecto cuando falta un dato del RDSR (colimación y punto de referencia)."""
from copy import deepcopy
from dataclasses import replace
import json
import math
from types import SimpleNamespace

import pydicom
from pydicom.sequence import Sequence
import pytest

from dermadose.entrada.config import Equipment
from dermadose.domain import InputError, IrradiationEvent
from dermadose.calculo.engine import calculate, normalize
from dermadose.entrada.irp import verify_irp
from dermadose.entrada.missing_data import FIELD_QUALITY, SRP_QUALITY, fill_srp, reference_point_code
from dermadose.entrada.rdsr import read_rdsr
from dermadose.entrada.research_policy import prepare_events, research_policy
from dermadose.estudios.synthetic import coded, item, make_synthetic_rdsr


@pytest.fixture
def equipment():
    return Equipment.load(__import__("importlib").resources.files(
        "dermadose").joinpath("data/equipo_sintetico.json"))


def variant(equipment, tmp_path, change):
    data = deepcopy(equipment.raw)
    change(data)
    path = tmp_path / "variant.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return Equipment.load(path)


def edited_rdsr(tmp_path, remove=(), add_event=(), add_root=()):
    path = make_synthetic_rdsr(tmp_path / "base.dcm")
    ds = pydicom.dcmread(path)
    root = ds.ContentSequence[0]
    for node in root.ContentSequence:
        if node.ConceptNameCodeSequence[0].CodeValue != "113706":
            continue
        node.ContentSequence = Sequence([n for n in node.ContentSequence
                                         if n.ConceptNameCodeSequence[0].CodeValue not in remove])
        node.ContentSequence.extend([factory() for factory in add_event])
    root.ContentSequence.extend([factory() for factory in add_root])
    out = tmp_path / "edited.dcm"
    ds.save_as(out, enforce_file_format=True)
    return out


def definition(code="113860", meaning="15cm from Isocenter toward Source"):
    return lambda: item("CODE", "113780", "Reference Point Definition", value_code=coded(code, meaning))


def text_definition(text):
    def make():
        node = item("TEXT", "113780", "Reference Point Definition")
        node.TextValue = text
        return node
    return make


def test_field_from_kap_over_ka_r_square_at_detector(tmp_path, equipment):
    reference = read_rdsr(make_synthetic_rdsr(tmp_path / "ref.dcm")).events
    events = read_rdsr(edited_rdsr(tmp_path, remove={"113789", "113788"})).events
    assert events[0].field_width_mm is None and events[0].field_height_mm is None
    ev = normalize(events[0], equipment)
    # KAP/Ka,r = 0.01 m2 at 550 mm; at the detector (1100 mm) 0.04 m2, a 200 mm square.
    assert ev.field_width_mm == pytest.approx(200.) and ev.field_height_mm == pytest.approx(200.)
    assert ev.quality["field_size"] == FIELD_QUALITY
    assert ev.original["field_from_kap"]["area_at_reference_point_m2"] == pytest.approx(.01)
    assert verify_irp(ev, equipment)["kap_area"]["classification"].startswith("not_independent")
    estimated = calculate(events, equipment, "free_air")
    original = calculate(reference, equipment, "free_air")
    assert estimated.summary["psd_point_gy"] == pytest.approx(original.summary["psd_point_gy"])
    assert any("KAP/Ka,r" in text for text in estimated.summary["assumptions"])
    assert not any("KAP/Ka,r" in text for text in original.summary["assumptions"])


def test_field_from_kap_uses_circular_profile_shape(tmp_path, equipment):
    circular = variant(equipment, tmp_path, lambda d: d["geometry"].update(collimation_shape="circular"))
    ev = normalize(read_rdsr(edited_rdsr(tmp_path, remove={"113789", "113788"})).events[0], circular)
    assert ev.field_width_mm == pytest.approx(math.sqrt(4*.04/math.pi)*1000.)
    assert ev.field_shape == "circular"


def test_no_kap_or_partial_collimation_still_stops(tmp_path, equipment):
    no_kap = read_rdsr(edited_rdsr(tmp_path, remove={"113789", "113788", "122130"})).events
    with pytest.raises(InputError, match="field_width_mm"):
        calculate(no_kap, equipment, "free_air")
    partial = read_rdsr(edited_rdsr(tmp_path, remove={"113789"})).events
    with pytest.raises(InputError, match="field_width_mm"):
        calculate(partial, equipment, "free_air")


def test_area_present_is_not_replaced_by_kap(tmp_path, equipment):
    area = lambda: item("NUM", "113790", "Collimated Field Area", value=.03, unit="m2")
    ev = normalize(read_rdsr(edited_rdsr(tmp_path, remove={"113789", "113788"}, add_event=[area])).events[0],
                   equipment)
    assert ev.quality["field_size"] == "square_equivalent_from_collimated_field_area"
    assert ev.field_width_mm == pytest.approx(math.sqrt(.03)*1000.)


@pytest.mark.parametrize("add_event, add_root", [
    ([definition()], []),
    ([text_definition("15 cm from isocenter toward source")], []),
    ([], [definition()]),
])
def test_srp_from_reference_point_definition(tmp_path, equipment, add_event, add_root):
    # The profile point (600 mm) differs from the RDSR definition (700 - 150 = 550 mm).
    other = variant(equipment, tmp_path, lambda d: d["geometry"].update(source_to_irp_mm=600))
    report = read_rdsr(edited_rdsr(tmp_path, remove={"113737"}, add_event=add_event, add_root=add_root))
    assert report.events[0].srp_mm is None
    ev, = fill_srp(report.events[:1], other)
    assert ev.srp_mm == pytest.approx(550.)
    assert ev.quality["srp_mm"] == SRP_QUALITY
    assert ev.original["srp_from_reference_point_definition"]["distance_sources"]["sod"] == "rdsr"
    result = calculate(report.events, other, "free_air")
    reference = calculate(read_rdsr(make_synthetic_rdsr(tmp_path / "ref.dcm")).events, other, "free_air")
    assert result.summary["psd_point_gy"] == pytest.approx(reference.summary["psd_point_gy"])
    assert any("113780" in text for text in result.summary["assumptions"])


def test_present_srp_and_unconvertible_definitions_are_kept(tmp_path, equipment):
    present = read_rdsr(edited_rdsr(tmp_path, add_event=[definition("113965", "100cm from X-Ray Source")])).events
    assert fill_srp(present, equipment)[0].srp_mm == pytest.approx(550.)
    table = read_rdsr(edited_rdsr(tmp_path, remove={"113737"},
                                  add_event=[definition("113862", "1cm above Tabletop")])).events
    assert fill_srp(table, equipment)[0].srp_mm is None
    # Without a usable definition the profile's reference point is used, and said so.
    ev = normalize(table[0], equipment)
    assert ev.srp_mm == pytest.approx(550.) and ev.quality["srp_mm"] == "defaulted_from_equipment_configuration"


def test_reference_point_codes():
    assert reference_point_code({"value_type": "CODE", "scheme": "DCM", "code": "113941"}) == "113941"
    assert reference_point_code({"value_type": "TEXT", "text": "In detector plane"}) == "113941"
    assert reference_point_code({"value_type": "TEXT", "text": "15cm below BeamIsocenter"}) == "113860"
    assert reference_point_code({"value_type": "TEXT", "text": "IRP"}) is None
    assert reference_point_code(None) is None


def _policy_equipment(block, name="research_policy"):
    geometry = dict(source_to_detector_mm=1100., source_to_isocenter_mm=700., source_to_irp_mm=550.)
    return SimpleNamespace(raw={name: block}, geometry=geometry, geometry_for=lambda _: geometry)


def test_research_policy_block_and_legacy_name():
    assert research_policy({"research_policy": {"allow_research_assumptions": True}}) == {
        "allow_research_assumptions": True}
    assert research_policy({"azurion_profile": {"name": "generic", "allow_research_assumptions": True}}) == {
        "allow_research_assumptions": True}
    with pytest.raises(InputError, match="no ambos"):
        research_policy({"research_policy": {"a": 1}, "azurion_profile": {"name": "generic"}})
    with pytest.raises(InputError, match="azurion_profile.name"):
        research_policy({"azurion_profile": {"name": "otro"}})


def test_missing_srp_reaches_profile_default_under_research_policy():
    ev = IrradiationEvent(uid="x", plane="single", sid_mm=1100., sod_mm=700., srp_mm=None, ka_r_gy=.01)
    out, = prepare_events([ev], _policy_equipment({"allow_research_assumptions": True}))
    assert out.srp_mm is None    # normalize() fills it from the profile afterwards
    # SRP = 0 (imposible): se toma la del perfil, con constancia.
    out, = prepare_events([replace(ev, srp_mm=0.)], _policy_equipment({"allow_research_assumptions": True}))
    assert out.srp_mm == 550. and out.original["recuperaciones"]["srp_mm"]["metodo"] == "perfil_del_equipo"
