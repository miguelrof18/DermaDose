import json
from copy import deepcopy
from pathlib import Path

import pytest

from dermadose.domain import InputError
from dermadose.entrada.profile import to_internal

EQUIPOS = Path(__file__).resolve().parents[1] / "equipos"


def test_perfil_emulacion_radimetrics():
    datos = json.loads((EQUIPOS / "emulacion_radimetrics.json").read_text(encoding="utf-8"))
    interno = to_internal(datos, EQUIPOS)
    assert datos["device"]["name"] == "Emulación Radimetrics"
    assert interno["geometry"]["table_attenuation_per_event"] is True
    assert interno["table_attenuation"]["thickness_mm"] == 30


def test_los_demas_perfiles_siguen_rayo_a_rayo():
    for nombre in ("azurion_hemodinamica_1.json", "azurion_hemodinamica_1_radimetrics.json"):
        datos = json.loads((EQUIPOS / nombre).read_text(encoding="utf-8"))
        assert "table_attenuation_per_event" not in to_internal(datos, EQUIPOS)["geometry"]


def test_per_event_debe_ser_booleano():
    datos = json.loads((EQUIPOS / "emulacion_radimetrics.json").read_text(encoding="utf-8"))
    malo = deepcopy(datos); malo["table"]["transmission"]["per_event"] = "sí"
    with pytest.raises(InputError, match="per_event"):
        to_internal(malo, EQUIPOS)
