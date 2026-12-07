import json, math
from pathlib import Path

import numpy as np
import pytest

from dermadose.domain import InputError
from dermadose.haz.table_attenuation import (HVLTable, effective_energy_kev, equivalent_thickness_mm,
                                                 mass_attenuation, profile_with_hvl_table, transmission)

REPO = Path(__file__).resolve().parents[1]
DATA = REPO/"dermadose"/"data"


def test_effective_energy_reproduces_hvl():
    for hvl in (2.5, 4.0, 7.0, 10.0):
        e = effective_energy_kev(hvl)
        mu = float(mass_attenuation("aluminium", e))*2.699
        assert math.log(2)/mu*10 == pytest.approx(hvl, rel=1e-9)


def test_transmission_rises_with_hvl_and_follows_path_length():
    t = transmission([3., 6., 9.], 5.)
    assert np.all(np.diff(t) > 0)
    t0 = float(transmission(5., 5.))
    assert float(transmission(5., 5., 60.)) == pytest.approx(t0**2)
    assert float(transmission(5., 5., 89.)) == pytest.approx(float(transmission(5., 5., 80.)))


def test_equivalent_thickness_round_trip():
    t = equivalent_thickness_mm(0.8, 6.3)
    assert float(transmission(6.3, t)) == pytest.approx(0.8)
    with pytest.raises(InputError):
        equivalent_thickness_mm(1.2, 6.3)


def test_hvl_tables_from_both_dataset_formats():
    spek = HVLTable(DATA/"derived_azurion_hvl")
    assert spek.at(80, 0.1, 4.270081) == pytest.approx(4.98, abs=0.01)
    ben = HVLTable(DATA/"benmakhlouf_2011")
    assert ben.at(80, 0.2, 3.1) == pytest.approx(5.71)
    assert 2.76 < ben.at(60, 0., 4.9) < 3.09          # between the 4.1 and 5.1 mm families
    with pytest.raises(InputError):
        ben.at(300, 0.2, 3.1)


def test_profile_copy_uses_table_total_and_loads():
    path = REPO/"tests"/"data"/"equipos_internos"/"azurion_benmakhlouf_spekpy.json"
    profile = json.loads(path.read_text(encoding="utf8"))
    out = profile_with_hvl_table(profile, path.parent, t0_reference=0.8, kvp_ref=70, cu_ref=0.4, al_with_cu_mm=1.0)
    assert "table_total" in out["factors"] and "table_normal" not in out["factors"]
    from dermadose.entrada.config import Factor
    f = Factor.from_dict("table_total", out["factors"]["table_total"])
    assert float(f.evaluate(kvp=70., filtration_mm_cu=0.4, table_angle_deg=0.)) == pytest.approx(0.8, abs=1e-4)
    assert float(f.evaluate(kvp=110., filtration_mm_cu=0.4, table_angle_deg=0.)) > 0.8
    with pytest.raises(InputError):
        profile_with_hvl_table(profile, path.parent, thickness_mm=3., t0_reference=0.8)


def test_aluminium_with_cu_only_in_filtered_columns():
    ben = HVLTable(DATA/"benmakhlouf_2011")
    kvp, cu, h = ben.grid(3.1, 1.0)
    i = list(kvp).index(80.)
    assert h[i, 0] == pytest.approx(3.12)                       # no Cu: fixed 3.1 mm Al only
    assert h[i, list(cu).index(0.2)] == pytest.approx(ben.at(80, 0.2, 4.1))


def _table_total(path):
    from dermadose.entrada.config import Factor
    from dermadose.haz.table_attenuation import expand_table_attenuation
    data = json.loads(path.read_text(encoding="utf8"))
    expand_table_attenuation(data, path.parent)
    return Factor.from_dict("table_total", data["factors"]["table_total"]), data


@pytest.mark.parametrize("name", ["tests/data/equipos_internos/azurion_benmakhlouf_spekpy.json", "tests/data/equipos_internos/benmakhlouf_tabulado.json",
                                  "tests/data/equipos_internos/equipo_benmakhlouf_investigacion.json"])
def test_research_profiles_use_hvl_table_anchored_at_080(name):
    f, data = _table_total(REPO/name)
    assert "table_normal" not in data["factors"] and "table_angular" not in data["factors"]
    assert float(f.evaluate(kvp=70., filtration_mm_cu=0.4, table_angle_deg=0.)) == pytest.approx(0.8, abs=2e-3)
    t60 = float(f.evaluate(kvp=60., filtration_mm_cu=0.4, table_angle_deg=0.))
    t110 = float(f.evaluate(kvp=110., filtration_mm_cu=0.4, table_angle_deg=0.))
    assert t60 < 0.8 < t110
    t0 = float(f.evaluate(kvp=80., filtration_mm_cu=0.1, table_angle_deg=0.))
    assert float(f.evaluate(kvp=80., filtration_mm_cu=0.1, table_angle_deg=60.)) == pytest.approx(t0**2, rel=1e-3)
    assert data["_table_attenuation"]["thickness_mm"] > 0 and "table_attenuation" not in data


def test_expanded_configuration_validates_again_and_rejects_double_count():
    from dermadose.entrada.config import Equipment
    path = REPO/"tests"/"data"/"equipos_internos"/"benmakhlouf_tabulado.json"
    data = json.loads(path.read_text(encoding="utf8"))
    eq = Equipment.from_dict(data, base_directory=path.parent)
    assert "table_total" in eq.factors
    again = Equipment.from_dict(eq.raw, base_directory=path.parent)       # as in the uncertainty draws
    assert again.factors["table_total"].grid == eq.factors["table_total"].grid
    data["factors"]["table_normal"] = {"value": 0.8, "provenance": "x", "identifier": "x"}
    with pytest.raises(InputError):
        Equipment.from_dict(data, base_directory=path.parent)
