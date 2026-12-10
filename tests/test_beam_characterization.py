"""Beam characterization from anode angle and HVL, with a stand-in spectrum model.

SpekPy is not needed: ``spectral.generate_spectrum`` is replaced by a small
Kramers spectrum with power-law attenuation, whose HVL depends on the aluminium
and on the anode angle like a real tube. Run the real thing on a computer with
SpekPy: python -m dermadose.perfil PERFIL --caracterizar.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from perfiles_prueba import completo
from scipy.optimize import brentq

from dermadose import DATA_DIR
import dermadose.haz.beam_characterization as bc
import dermadose.haz.spectral as spectral
from dermadose.haz.surface_factors import make_event_provider
from dermadose.domain import InputError
from dermadose.entrada.profile import main as profile_main, to_internal

CALLS = {"n": 0}


def _mu(e, a, b):
    return a*(e/30.)**-3 + b


def fake_spectrum(kvp, total_al_mm, cu_mm, *, anode_angle_deg=12., dk_kev=.5):
    CALLS["n"] += 1
    e = np.arange(5.25, float(kvp), dk_kev)
    self_filtration = 0.004/np.sin(np.radians(anode_angle_deg))          # anode heel: smaller angle, harder beam
    phi = (kvp - e)*np.exp(-_mu(e, 1.1, .15)*0.27*total_al_mm - _mu(e, 10., .2)*0.896*cu_mm
                           - _mu(e, 60., .5)*self_filtration)
    mu_air = _mu(e, .35, .025)
    w = e*phi*mu_air
    att = _mu(e, 1.1, .15)*0.27

    def frac(t):
        return np.dot(w, np.exp(-att*t))/w.sum()
    hvl1 = brentq(lambda t: frac(t) - .5, 0., 60.)
    qvl = brentq(lambda t: frac(t) - .25, 0., 120.)
    audit = {"generator": "sustituto de prueba", "version": "test", "anode_angle_deg": anode_angle_deg, "dk_kev": dk_kev,
             "kvp": kvp, "total_al_mm": total_al_mm, "cu_mm": cu_mm, "hvl1_mm_al": hvl1, "hvl2_mm_al": qvl - hvl1,
             "homogeneity": hvl1/(qvl - hvl1)}
    return e, phi, mu_air, audit


@pytest.fixture(autouse=True)
def stand_in(monkeypatch, tmp_path):
    monkeypatch.setattr(spectral, "generate_spectrum", fake_spectrum)
    monkeypatch.setattr(bc, "spekpy_version", lambda: "sustituto")
    monkeypatch.setenv("DERMADOSE_CACHE", str(tmp_path/"cache"))
    CALLS["n"] = 0


def measured(al=3.4, angle=12., with_cu=1.0, noise=None):
    rows = [(60, 0), (80, 0), (100, 0), (120, 0), (80, .1), (80, .4), (100, .9)]
    out = []
    for i, (kvp, cu) in enumerate(rows):
        hvl = fake_spectrum(kvp, al + (with_cu if cu else 0.), cu, anode_angle_deg=angle)[3]["hvl1_mm_al"]
        out.append({"kvp": kvp, "cu_mm": cu, "hvl_mm_al": round(hvl*(noise or {}).get(i, 1.), 3)})
    return out


def test_fit_recovers_the_aluminium_and_checks_with_copper():
    fit = bc.fit_fixed_filtration(measured(), 12., 1.0)
    assert fit["fixed_filtration_mm_al"] == pytest.approx(3.4, abs=0.01)
    roles = {r["role"] for r in fit["hvl"]}
    assert roles == {"ajuste", "comprobacion"}
    assert max(abs(r["relative_difference"]) for r in fit["hvl"]) < 0.005
    assert not fit["warnings"]


def test_each_voltage_weighs_the_same():
    one = bc.fit_fixed_filtration(measured(), 12., 1.0)
    repeated = measured() + [dict(measured()[1]) for _ in range(5)]   # five more readings at 80 kV
    assert bc.fit_fixed_filtration(repeated, 12., 1.0)["fixed_filtration_mm_al"] == pytest.approx(
        one["fixed_filtration_mm_al"], abs=0.002)


def test_copper_checks_warn_above_5_percent_and_stop_above_10():
    warn = bc.fit_fixed_filtration(measured(noise={5: 1.07}), 12., 1.0)
    assert any("80 kV y 0.4 mm Cu" in w for w in warn["warnings"])
    with pytest.raises(InputError, match="filtro declarado"):
        bc.fit_fixed_filtration(measured(noise={5: 1.12}), 12., 1.0)


def test_in_a_run_a_failed_check_falls_back_instead_of_stopping(tmp_path):
    path, data = _profile(tmp_path)
    data["beam"]["hvl_measured"] = measured(noise={5: 1.12})
    internal = to_internal(data, tmp_path)
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert any("no se pudo caracterizar el haz con SpekPy" in w for w in internal["_profile"]["warnings"])


def test_the_angle_is_not_fitted_and_a_wrong_angle_shifts_the_aluminium():
    right = bc.fit_fixed_filtration(measured(angle=12.), 12., 1.0)["fixed_filtration_mm_al"]
    wrong = bc.fit_fixed_filtration(measured(angle=12.), 10., 1.0)["fixed_filtration_mm_al"]
    assert wrong < right - 0.05


def test_minimum_data_and_missing_spekpy(monkeypatch):
    with pytest.raises(InputError, match="dos tensiones"):
        bc.fit_fixed_filtration([{"kvp": 80, "cu_mm": 0, "hvl_mm_al": 3.8}], 12.)

    def no_spekpy(*a, **k):
        raise InputError("Instale SpekPy: python -m pip install spekpy==2.5.4")
    monkeypatch.setattr(spectral, "generate_spectrum", no_spekpy)
    with pytest.raises(InputError, match="benmakhlouf_2011"):
        bc.fit_fixed_filtration([{"kvp": 60, "cu_mm": 0, "hvl_mm_al": 2.9},
                                 {"kvp": 80, "cu_mm": 0, "hvl_mm_al": 3.8}], 12.)


def test_tables_are_built_once_and_keyed_by_angle_and_aluminium(tmp_path):
    first = bc.ensure_dataset(12., 3.4, 1.0)
    built = CALLS["n"]
    assert built == len(bc.GRID["kvps"])*len(bc.GRID["copper"])*2
    assert bc.ensure_dataset(12., 3.4, 1.0) == first and CALLS["n"] == built       # reused, not rebuilt
    meta = json.loads((first/"metadata.json").read_text(encoding="utf-8"))
    assert sorted({s["total_al_mm"] for s in meta["spectra"]}) == [3.4, 4.4]
    assert meta["cache_key"] and bc.csv_sha256(first) == meta["files_sha256"]["derived_clinical.csv"]
    other = bc.ensure_dataset(11., 3.4, 1.0)
    assert other != first


def _profile(tmp_path, **beam_extra):
    beam = {"anode_angle_deg": {"value": 12, "source": "placa del tubo"},
            "al_with_cu_filter_mm": {"value": 1.0, "source": "RDSR"}, "hvl_measured": measured(), **beam_extra}
    data = completo({"device": {"name": "Sala 2"}, "beam": beam})
    path = tmp_path/"perfil_sala2.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path, data


def test_profile_with_hvl_and_no_aluminium_fits_and_builds_spectral_tables(tmp_path):
    path, data = _profile(tmp_path)
    internal = to_internal(data, tmp_path)
    beam = internal["_profile"]["beam_characterization"]
    assert beam["origin"] == "ajustado a las CHR medidas"
    assert beam["fixed_filtration_mm_al"] == pytest.approx(3.4, abs=0.01)
    assert internal["surface_factors"]["provider"] == "tabulated_water"
    assert internal["surface_factors"]["inherent_al_mm"] == pytest.approx(3.4, abs=0.01)
    assert Path(beam["tables"]).is_dir() and beam["tables_csv_sha256"]
    assert "beam.fixed_filtration_mm_al" not in internal["_profile"]["assumed_fields"]
    # the hvl check of the profile reads the generated tables (grid nodes)
    assert all(abs(r["relative_difference"]) < 0.01 for r in internal["_profile"]["hvl_check"])
    provider = make_event_provider(internal["surface_factors"], base_directory=tmp_path)
    for al in (3.4, 4.4):     # without and with the 1 mm Al of the Cu filters
        value = provider.dataset.evaluate("clinical", inherent_al_mm=round(beam["fixed_filtration_mm_al"] + al - 3.4, 4),
                                          kvp=80., added_cu_mm=0.1 if al > 3.4 else 0., field_side_cm=10.)
        assert 1.1 < float(value.k_bs) < 1.6 and 0.95 < float(value.k_f) < 1.1
    calls = CALLS["n"]
    to_internal(data, tmp_path)                       # second run: fit and tables from the cache
    assert CALLS["n"] == calls


def test_declared_aluminium_is_used_as_is(tmp_path):
    path, data = _profile(tmp_path, fixed_filtration_mm_al={"value": 3.0, "source": "medido"})
    data["dosimetry"] = {"surface_factors": "spectral"}
    beam = to_internal(data, tmp_path)["_profile"]["beam_characterization"]
    assert beam["origin"] == "declarado en el perfil" and beam["fixed_filtration_mm_al"] == 3.0


def _table3_hvl(al, kvp, cu=0.):
    from dermadose.haz.table_attenuation import HVLTable
    return HVLTable(DATA_DIR/"benmakhlouf_2011").at(kvp, cu, al)


def test_without_anode_angle_the_run_uses_benmakhlouf_and_estimates_al_from_its_hvl(tmp_path):
    hvl = [{"kvp": k, "cu_mm": 0, "hvl_mm_al": round(_table3_hvl(3.4, k), 3)} for k in (60, 80, 100, 120)]
    data = completo({"beam": {"hvl_measured": hvl}})
    internal = to_internal(data, tmp_path)                     # no error: nothing stops the run
    beam = internal["_profile"]["beam_characterization"]
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert beam["origin"] == "estimado con las CHR de la tabla 3 de Benmakhlouf"
    assert beam["fixed_filtration_mm_al"] == pytest.approx(3.4, abs=0.02)
    assert internal["surface_factors"]["inherent_al_mm"] == pytest.approx(3.4, abs=0.02)
    assert any("no declara el ángulo" in w for w in internal["_profile"]["warnings"])
    assert CALLS["n"] == 0                                     # SpekPy was never needed


def test_without_spekpy_the_run_falls_back_to_benmakhlouf(tmp_path, monkeypatch):
    def no_spekpy(*a, **k):
        raise InputError("Instale SpekPy: python -m pip install spekpy==2.5.4")
    monkeypatch.setattr(spectral, "generate_spectrum", no_spekpy)
    hvl = [{"kvp": k, "cu_mm": 0, "hvl_mm_al": round(_table3_hvl(3.1, k), 3)} for k in (60, 80, 100)]
    data = completo({"beam": {"anode_angle_deg": {"value": 12, "source": "placa"}, "hvl_measured": hvl}})
    internal = to_internal(data, tmp_path)
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert internal["_profile"]["beam_characterization"]["fixed_filtration_mm_al"] == pytest.approx(3.1, abs=0.02)
    assert any("SpekPy" in w for w in internal["_profile"]["warnings"])


def test_hvl_that_fit_nothing_still_do_not_stop_the_run(tmp_path):
    data = completo({"beam": {"hvl_measured": [{"kvp": 80, "cu_mm": 0, "hvl_mm_al": 20.}, {"kvp": 100, "cu_mm": 0, "hvl_mm_al": 25.}]}})
    internal = to_internal(data, tmp_path)
    beam = internal["_profile"]["beam_characterization"]
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert beam["origin"] == "valor nominal supuesto (no declarado)" and beam["fixed_filtration_mm_al"] == 3.1
    assert any("Tampoco se pudo estimar" in w for w in internal["_profile"]["warnings"])


def test_without_hvl_nothing_changes(tmp_path):
    internal = to_internal(completo({"device": {"name": "x"}}), tmp_path)
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert internal["_profile"]["beam_characterization"]["origin"] == "declarado en el perfil"
    assert CALLS["n"] == 0


def test_caracterizar_writes_a_profile_that_does_not_fit_again(tmp_path, capsys):
    path, _ = _profile(tmp_path)
    assert profile_main([str(path), "--caracterizar", "--tablas", str(tmp_path/"tablas_sala2")]) == 0
    printed = capsys.readouterr().out
    assert "Al fijo ajustado: 3.39" in printed or "Al fijo ajustado: 3.40" in printed
    assert "comprobacion" in printed
    copy = json.loads((tmp_path/"perfil_sala2_caracterizado.json").read_text(encoding="utf-8"))
    assert copy["beam"]["fixed_filtration_mm_al"]["value"] == pytest.approx(3.4, abs=0.01)
    assert "ajustado con --caracterizar" in copy["beam"]["fixed_filtration_mm_al"]["source"]
    assert copy["beam"]["spectral_dataset"] == "tablas_sala2" and copy["dosimetry"]["surface_factors"] == "spectral"
    calls = CALLS["n"]
    internal = to_internal(copy, tmp_path)
    assert CALLS["n"] == calls                                   # neither fit nor tables are recomputed
    assert internal["_profile"]["beam_characterization"]["origin"] == "declarado en el perfil"
    assert Path(internal["surface_factors"]["dataset_directory"]).resolve() == (tmp_path/"tablas_sala2").resolve()


def test_caracterizar_without_spekpy_explains_the_alternative(tmp_path, monkeypatch, capsys):
    def no_spekpy(*a, **k):
        raise InputError("Instale SpekPy: python -m pip install spekpy==2.5.4")
    monkeypatch.setattr(spectral, "generate_spectrum", no_spekpy)
    path, _ = _profile(tmp_path)
    assert profile_main([str(path), "--caracterizar"]) == 2
    assert "benmakhlouf_2011" in capsys.readouterr().out
