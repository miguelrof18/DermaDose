"""Benmakhlouf (tabla 3) buscado por CHR medida y lado del campo."""
from types import SimpleNamespace

import numpy as np
import pytest

from dermadose.domain import InputError
from dermadose.haz.surface_factors import benmakhlouf_2011, make_event_provider
from dermadose.haz.table_attenuation import MeasuredHVLTable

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
    # Hasta 10 kV fuera de las tensiones medidas se prolonga con la pendiente extrema.
    assert t.at(55, 0) == pytest.approx(2.83 - 5*(3.76 - 2.83)/20)
    assert t.extrapolated(55) and not t.extrapolated(80)
    with pytest.raises(InputError):
        t.at(135, .4)
    with pytest.raises(InputError):
        t.at(80, .9)
    kvp, cu, h = t.grid()
    assert list(cu) == [0., .1, .4] and list(kvp) == [50, 60, 80, 100, 120, 130] and h.shape == (6, 3)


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
