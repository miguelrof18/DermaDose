import dataclasses

import pytest

from dermadose.entrada.research_policy import omit_negligible_invalid
from dermadose.domain import InputError


@dataclasses.dataclass(frozen=True)
class Ev:
    uid: str
    ka_r_gy: float
    sid_mm: float | None = 1200.
    sod_mm: float | None = 800.
    srp_mm: float | None = 650.
    plane: str = "A"


class Equipo:
    def __init__(self, geometry=None):
        self.geometry = geometry or {}

    def geometry_for(self, plane):
        return self.geometry


def test_omite_geometria_invalida_con_kerma_despreciable():
    eventos = [Ev("1", 0.02), Ev("2", 6.8e-6, sid_mm=0.), Ev("3", 0.03)]
    quedan, omitidos = omit_negligible_invalid(eventos, Equipo())
    assert [e.uid for e in quedan] == ["1", "3"]
    assert omitidos[0]["event_index"] == 2 and omitidos[0]["invalid_distances"] == ["sid_mm=0.0"]


def test_por_fraccion_del_total():
    # 0,5 mGy supera 0,1 mGy pero es menos del 0,1 % de 1 Gy.
    quedan, omitidos = omit_negligible_invalid([Ev("1", 1.0), Ev("2", 5e-4, sod_mm=None)], Equipo())
    assert len(quedan) == 1 and omitidos[0]["event_uid"] == "2"


def test_no_omite_kerma_relevante_ni_distancias_del_perfil():
    eventos = [Ev("1", 0.02), Ev("2", 0.01, sid_mm=0.)]
    quedan, omitidos = omit_negligible_invalid(eventos, Equipo())
    assert len(quedan) == 2 and not omitidos            # lo rechazará la validación, como antes
    quedan, omitidos = omit_negligible_invalid([Ev("1", 0.02), Ev("2", 1e-6, srp_mm=None)],
                                               Equipo({"source_to_irp_mm": 650.}))
    assert len(quedan) == 2 and not omitidos            # el perfil da la distancia que falta


def test_todos_omitidos_es_error():
    with pytest.raises(InputError):
        omit_negligible_invalid([Ev("1", 1e-6, sid_mm=0.)], Equipo())
