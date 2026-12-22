"""Factores por defecto introducidos a mano en el perfil (bloque default_factors)."""
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from dermadose.calculo.engine import calculate
from dermadose.calculo.incertidumbre import components
from dermadose.domain import InputError
from dermadose.entrada.config import Equipment, Factor
from dermadose.entrada.default_factors import SUGGESTED, text
from dermadose.entrada.profile import to_internal
from dermadose.haz.surface_factors import benmakhlouf_2011
from dermadose.entrada.rdsr import read_rdsr
from dermadose.estudios.synthetic import make_synthetic_rdsr
from perfiles_prueba import completo

ROOT = Path(__file__).resolve().parents[1]

MANUAL = {"cf": 1.1, "table_transmission": 0.75, "backscatter": 1.4, "water_air": 1.05}


def sin_caracterizar(**extra):
    """Sala sin medidas: ni filtración, ni CHR, ni CF, ni transmisión."""
    data = completo({"default_factors": {**MANUAL, **extra}})
    data["beam"].pop("fixed_filtration_mm_al")
    data["calibration"] = {}
    data["table"]["transmission"] = {"model": "chr"}
    return data


@pytest.fixture
def sintetico(tmp_path):
    """Configuración interna con tablas y un evento, para calcular sobre una superficie plana."""
    cfg = json.loads((ROOT/"tests/data/equipos_internos/equipo_benmakhlouf_investigacion.json").read_text())
    cfg.setdefault("research_policy", {})
    return cfg, replace(read_rdsr(make_synthetic_rdsr(tmp_path/"s.dcm")).events[0], kvp=80, filtration_mm_cu=.1)


def test_suggested_values_match_the_published_table():
    r = benmakhlouf_2011().evaluate("clinical", inherent_al_mm=3.1, kvp=80, added_cu_mm=.2, field_side_cm=15)
    assert SUGGESTED["backscatter"][0] == pytest.approx(float(r.k_bs), abs=.005)
    assert SUGGESTED["water_air"][0] == pytest.approx(float(r.k_f), abs=.005)


def test_uncharacterized_room_uses_the_manual_factors():
    internal = to_internal(sin_caracterizar())
    assert internal["factors"]["cf"]["value"] == 1.1
    assert internal["surface_factors"]["provider"] == "manual"
    assert internal["table_attenuation"]["model"] == "manual" and internal["table_attenuation"]["value"] == .75
    profile = internal["_profile"]
    assert {k: v["mode"] for k, v in profile["default_factors"]["usage"].items()} == dict.fromkeys(MANUAL, "missing")
    assert {"calibration.cf", "table.transmission", "dosimetry.surface_factors"} <= set(profile["assumed_fields"])
    assert sum("se usa el factor por defecto" in w for w in profile["warnings"]) == 4
    assert next(c for c in components(internal, "maniqui") if c["clave"] == "B")["param"] == [.85, 1.11]


def test_without_defaults_the_same_profile_is_still_rejected():
    data = sin_caracterizar(); del data["default_factors"]
    with pytest.raises(InputError, match="falta el campo"):
        to_internal(data)


def test_characterized_values_win_unless_always():
    base = to_internal(completo({}))
    reserve = to_internal(completo({"default_factors": MANUAL}))
    assert reserve["factors"]["cf"]["value"] == base["factors"]["cf"]["value"]
    assert reserve["surface_factors"]["provider"] == base["surface_factors"]["provider"]
    assert {v["mode"] for v in reserve["_profile"]["default_factors"]["usage"].values()} == {"fallback"}
    assert not any("factor por defecto" in w for w in reserve["_profile"]["warnings"])
    always = to_internal(completo({"default_factors": {**MANUAL, "always": True}}))
    assert always["factors"]["cf"]["value"] == 1.1 and always["surface_factors"]["k_bs"] == 1.4
    assert always["table_attenuation"]["value"] == .75
    solo_mesa = to_internal(completo({"default_factors": {"table_transmission": .7, "always": True}}))
    assert solo_mesa["table_attenuation"]["value"] == .7
    assert solo_mesa["surface_factors"] == base["surface_factors"] and solo_mesa["factors"] == base["factors"]


def test_manual_surface_factors_keep_the_modelled_transmission():
    """Solo B y f a mano: la transmisión sigue saliendo de las CHR del haz caracterizado."""
    data = completo({"default_factors": {"backscatter": 1.4, "water_air": 1.05, "always": True}})
    manual, base = to_internal(data), to_internal(completo({}))
    from dermadose.haz.table_attenuation import expand_table_attenuation
    for internal in (manual, base):
        expand_table_attenuation(internal, Path("."))
    assert manual["factors"]["table_total"]["grid"] == base["factors"]["table_total"]["grid"]


@pytest.mark.parametrize("block,match", [
    ({"backscatter": 1.4}, "default_factors.water_air"), ({"water_air": 1.03}, "default_factors.backscatter"),
    ({"table_transmission": 1.2}, "table_transmission"), ({"cf": 0}, "default_factors.cf"),
    ({"backscatter": .9, "water_air": 1.03}, "backscatter"), ({"cf": "1"}, "default_factors.cf"),
    ({"always": True}, "always"), ({"always": "true"}, "always"), ({"otro": 1}, "campos desconocidos"),
])
def test_invalid_blocks_are_rejected(block, match):
    with pytest.raises(InputError, match=match):
        to_internal(completo({"default_factors": block}))


def test_factor_falls_back_only_outside_its_range():
    f = Factor.from_dict("cf", {"provenance": "p", "identifier": "i", "axes": {"kvp": [70., 100.]}, "grid": [1.02, 1.05],
                                "fallback_value": 2.})
    values, reason = f.evaluate_or_default(kvp=np.array([60., 85., 100., np.nan]))
    assert values == pytest.approx([2., 1.035, 1.05, 2.])
    assert "no finito" in reason
    assert f.evaluate_or_default(kvp=85.)[1] is None
    strict = replace(f, fallback=None)
    with pytest.raises(InputError):
        strict.evaluate_or_default(kvp=60.)
    assert f.evaluate_or_default(kvp=None)[0] == 2.


def con_reserva(cfg):
    cfg = json.loads(json.dumps(cfg))
    cfg["surface_factors"]["default_factors"] = {"k_bs": 1.4, "k_f": 1.05}
    cfg["table_attenuation"]["default_value"] = .75
    cfg["factors"]["cf"] = {"value": 1., "provenance": "p", "identifier": "PROFILE-CF"}
    return cfg


def test_only_the_failing_event_uses_the_defaults(sintetico):
    cfg, good = sintetico
    bad = replace(good, uid="fuera", kvp=160)            # por encima de la tabla (150 kV)
    with pytest.raises(InputError, match="fuera"):
        calculate([good, bad], Equipment.from_dict(cfg), "skin_dose", detailed=False)
    equipment = Equipment.from_dict(con_reserva(cfg))
    both = calculate([good, bad], equipment, "skin_dose", detailed=False)
    air = calculate([bad], equipment, "free_air", detailed=False)
    alone = calculate([good], Equipment.from_dict({**cfg, "factors": con_reserva(cfg)["factors"]}), "skin_dose", detailed=False)
    np.testing.assert_allclose(both.total_gy - alone.total_gy, air.total_gy*.75*1.4*1.05, rtol=1e-12, atol=1e-15)
    assert both.summary["events"][0]["default_factors"] == {}
    used = both.summary["default_factors"]
    assert [(u["factor"], u["event_indices"]) for u in used] == [
        ("table_transmission", [2]), ("backscatter", [2]), ("water_air", [2])]
    assert any("1 de 2 eventos" in a for a in both.summary["assumptions"])
    json.dumps(both.summary, allow_nan=False)


def test_event_without_beam_quality(sintetico):
    cfg, ev = sintetico
    unknown = replace(ev, kvp=None, filtration_mm_cu=None)
    with pytest.raises(InputError, match="kVp"):
        calculate([unknown], Equipment.from_dict(cfg), "skin_dose", detailed=False)
    equipment = Equipment.from_dict(con_reserva(cfg))
    dose = calculate([unknown], equipment, "skin_dose", detailed=False)
    air = calculate([unknown], equipment, "free_air", detailed=False)
    np.testing.assert_allclose(dose.total_gy, air.total_gy*.75*1.4*1.05, rtol=1e-12)


def test_kernel_is_off_only_for_events_with_a_constant_backscatter(sintetico):
    cfg, ev = sintetico
    cfg = con_reserva(cfg); cfg["scatter_kernel"] = {"enabled": True}
    result = calculate([ev, replace(ev, uid="fuera", kvp=160)], Equipment.from_dict(cfg), "skin_dose", detailed=False)
    samples = [e["scatter_kernel_per_sample"][0] for e in result.summary["events"]]
    assert samples[0] and samples[1] is None
    assert any("Núcleo de retrodispersión desactivado en 1 evento" in a for a in result.summary["assumptions"])


def test_effective_configuration_reloads_unchanged(sintetico):
    cfg, ev = sintetico
    first = Equipment.from_dict(con_reserva(cfg))
    again = Equipment.from_dict(json.loads(json.dumps(first.raw)))
    bad = replace(ev, kvp=160)
    np.testing.assert_array_equal(calculate([bad], first, "skin_dose", detailed=False).total_gy,
                                  calculate([bad], again, "skin_dose", detailed=False).total_gy)


def test_text_for_the_report():
    assert text([]) is None
    assert "calibración 1 en todos los eventos" in text([{"label": "Factor de calibración", "value": 1., "event_indices": [1, 2],
                                                        "event_count": 2, "factor": "cf", "reasons": []}])
