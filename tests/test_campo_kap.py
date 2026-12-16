"""El campo declarado en el RDSR se reduce cuando KAP/Ka,r indica un área irradiada menor."""
from dataclasses import replace
import math

import pytest

from dermadose.entrada.missing_data import FIELD_KAP_TOLERANCE, field_scaled_to_kap
from dermadose.domain import IrradiationEvent


def evento(**cambios):
    base = dict(uid="1", plane="113622", mode="P", ka_r_gy=0.010, kap_gy_m2=None, kvp=80., filtration_mm_cu=0.4,
                exposure_mas=None, primary_deg=0., secondary_deg=0., primary_end_deg=None, secondary_end_deg=None,
                table_mm=(0., 0., 0.), table_system="legacy", sid_mm=1200., sod_mm=810., srp_mm=660.,
                field_width_mm=300., field_height_mm=380., field_shape=None, timestamp=None, quality={}, original={},
                field_reference="detector")
    base.update(cambios)
    return IrradiationEvent(**base)


def area_irp_m2(ev):
    return ev.field_width_mm*ev.field_height_mm*1e-6*(ev.srp_mm/ev.sid_mm)**2


def test_reduces_to_kap_area_keeping_aspect():
    ev = evento()
    ev = replace(ev, kap_gy_m2=0.6*ev.ka_r_gy*area_irp_m2(ev))
    w, h, audit = field_scaled_to_kap(ev, "rectangular", ev.sid_mm, ev.srp_mm)
    assert w*h == pytest.approx(0.6*300*380)
    assert w/h == pytest.approx(300/380)
    assert audit["area_ratio"] == pytest.approx(0.6)


def test_consistent_or_larger_kap_keeps_declared_field():
    ev = evento()
    for ratio in (1 - FIELD_KAP_TOLERANCE/2, 1.08):
        assert field_scaled_to_kap(replace(ev, kap_gy_m2=ratio*ev.ka_r_gy*area_irp_m2(ev)),
                                   "rectangular", ev.sid_mm, ev.srp_mm) is None


def test_missing_kap_keeps_declared_field():
    assert field_scaled_to_kap(evento(), "rectangular", 1200., 660.) is None


def test_circular_field_uses_its_area():
    ev = evento(field_width_mm=300., field_height_mm=300.)
    ev = replace(ev, kap_gy_m2=0.5*ev.ka_r_gy*math.pi/4*area_irp_m2(ev))
    w, h, audit = field_scaled_to_kap(ev, "circular", ev.sid_mm, ev.srp_mm)
    assert w == pytest.approx(300*math.sqrt(0.5))
