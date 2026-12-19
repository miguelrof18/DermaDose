"""Benmakhlouf (tabla 3) buscado por CHR medida y lado del campo."""
from types import SimpleNamespace

import numpy as np
import pytest

from dermadose.domain import InputError
from dermadose.haz.surface_factors import benmakhlouf_2011, make_event_provider
from dermadose.entrada.config import Factor
from dermadose.haz.table_attenuation import MeasuredHVLTable, delorenzo_factor, table_total_factor

CHR = [{"kvp": k, "cu_mm": c, "hvl_mm_al": h} for k, c, h in (
    (60, 0, 2.83), (80, 0, 3.76), (100, 0, 4.7), (120, 0, 5.45),
    (60, .1, 4.03), (80, .1, 5.39), (100, .1, 6.5), (120, .1, 7.35),
    (60, .4, 5.49), (80, .4, 7.34), (100, .4, 8.6), (120, .4, 9.53))]


def _evento(kvp, cu):
    return SimpleNamespace(uid="e1", kvp=kvp, filtration_mm_cu=cu, quality={})


def test_measured_hvl_interpolates_in_kvp_and_cu_without_extrapolating():
    t = MeasuredHVLTable(CHR)
    assert t.at(80, .4) == pytest.approx(7.34)
    assert t.at(90, .4) == pytest.approx((7.34 + 8.6)/2)
    assert t.at(80, .25) == pytest.approx((5.39 + 7.34)/2)
    # Hasta 20 kV por debajo de las tensiones medidas se prolonga con la pendiente extrema.
    assert t.at(55, 0) == pytest.approx(2.83 - 5*(3.76 - 2.83)/20)
    assert t.extrapolated(55) and not t.extrapolated(80)
    with pytest.raises(InputError):
        t.at(135, .4)
    with pytest.raises(InputError):
        t.at(80, .9)
    kvp, cu, h = t.grid()
    assert list(cu) == [0., .1, .4] and list(kvp) == [40, 45, 50, 60, 80, 100, 120, 130] and h.shape == (8, 3)


def test_works_for_copper_beams_that_table_3_lacks_by_filtration():
    # 0,4 mm Cu con 5,27 mm Al: ningún haz de la tabla 3 tiene ese filtrado, pero su CHR sí está.
    p = make_event_provider({"provider": "benmakhlouf_2011_hvl", "inherent_al_mm": 4.27, "hvl_measured": CHR})
    pair = p.evaluate_event(_evento(80, .4), 15.**2)
    assert pair.audit["hvl_mm_al"] == pytest.approx(7.34)
    assert 1.2 < pair.k_bs < 1.6 and 1.0 < pair.k_f < 1.1


def test_factors_match_table_3_at_a_tabulated_hvl_and_side():
    p = make_event_provider({"provider": "benmakhlouf_2011_hvl", "inherent_al_mm": 2.5, "hvl_measured": CHR})
    import csv
    rows = list(csv.DictReader(open(benmakhlouf_2011().directory.joinpath("table3_clinical.csv"), encoding="utf-8")))
    r = next(r for r in rows if r["row_id"] == "T3-K50-Al2.5-Cu0-S10")
    same = [x for x in rows if x["hvl1_mm_al"] == r["hvl1_mm_al"] and x["field_side_cm"] == "10"]
    kb, kf = p.factors(float(r["hvl1_mm_al"]), 10.)
    assert float(kb) == pytest.approx(np.mean([float(x["k_bs"]) for x in same]))
    assert float(kf) == pytest.approx(np.mean([float(x["k_f"]) for x in same]))


def test_vector_query_and_side_outside_table_is_clamped_and_reported():
    p = make_event_provider({"provider": "benmakhlouf_2011_hvl", "inherent_al_mm": 4.27, "hvl_measured": CHR})
    pair = p.evaluate_event(_evento(80, .1), np.array([4.**2, 15.**2, 40.**2]))
    assert np.shape(pair.k_bs) == (3,) and pair.audit["field_side_clamped_to_table"]


@pytest.mark.parametrize("model", [table_total_factor, delorenzo_factor])
def test_low_kvp_fluoroscopy(model):
    rows = CHR + [{"kvp": k, "cu_mm": .9, "hvl_mm_al": h}
                  for k, h in [(60, 6.68), (80, 8.88), (100, 10.3), (120, 11.4)]]
    provider = make_event_provider({"provider": "benmakhlouf_2011_hvl", "inherent_al_mm": 4.27,
                                    "hvl_measured": rows})
    options = {"thickness_mm": 6.} if model is table_total_factor else {}
    new = model(provider.hvl, 4.27, **options)
    previous = MeasuredHVLTable(rows)
    previous.lower_margin_kvp = 15.
    old = model(previous, 4.27, **options)
    assert new["grid"][1:] == old["grid"]
    factor = Factor.from_dict("table_total", new)
    for k in (40, 44, 45, 47, 48, 49, 50):
        for cu in (0., .1, .25, .4, .9):
            pair = provider.evaluate_event(_evento(k, cu), 100.)
            assert pair.audit["hvl_extrapolated_in_kvp"]
            t = factor.evaluate(kvp=k, filtration_mm_cu=cu, table_angle_deg=20., field_area_cm2=100.)
            assert 0 < float(t) <= 1
    for k in (39.99, 130.01):
        with pytest.raises(InputError):
            provider.hvl.at(k, .4)
        with pytest.raises(InputError):
            factor.evaluate(kvp=k, filtration_mm_cu=.4, table_angle_deg=20., field_area_cm2=100.)


def test_invalid_extension_keeps_existing_copper_columns():
    rows = CHR + [{"kvp": 60, "cu_mm": .9, "hvl_mm_al": 3.},
                  {"kvp": 80, "cu_mm": .9, "hvl_mm_al": 8.},
                  {"kvp": 120, "cu_mm": .9, "hvl_mm_al": 11.}]
    table = MeasuredHVLTable(rows)
    with pytest.raises(InputError):
        table.at(45, .9)
    assert table.at(50, .9) == pytest.approx(.5)
    kvp, cu, _ = table.grid()
    assert kvp[0] == 50 and .9 in cu


def test_preserve_45_when_40_would_give_nonpositive_hvl():
    table = MeasuredHVLTable(CHR + [
        {"kvp": 60, "cu_mm": .9, "hvl_mm_al": 3.},
        {"kvp": 80, "cu_mm": .9, "hvl_mm_al": 6.5},
        {"kvp": 120, "cu_mm": .9, "hvl_mm_al": 11.}])
    assert table.grid()[0][0] == 45
    with pytest.raises(InputError):
        table.at(40, .9)
    limited = MeasuredHVLTable(CHR, margin_kvp=10)
    assert limited.grid()[0][0] == 50
