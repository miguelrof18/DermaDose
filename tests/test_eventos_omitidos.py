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


def test_sid_del_evento_mas_proximo_si_los_vecinos_no_coinciden():
    from dermadose.entrada.research_policy import _recover_sid

    @dataclasses.dataclass(frozen=True)
    class EvA:
        uid: str
        sid_mm: float
        timestamp: str
        sod_mm: float = 810.
        plane: str = "A"
        primary_deg: float = 0.
        secondary_deg: float = -2.

    # Caso real: el detector pasa de 1194,9 a 1104,8 mm y el evento intermedio registra SID = 0.
    eventos = [EvA("25", 1194.9, "20221213085445"), EvA("26", 0., "20221213085453"), EvA("27", 1104.8, "20221213085458")]
    r = _recover_sid(eventos, 1)
    assert r["value_mm"] == 1104.8 and r["method"] == "nearest_event_same_projection"
    assert r["range_of_nearby_values_mm"] == [1104.8, 1194.9]
    # Con otra proyección se toma la del mismo plano; con otro plano, ninguna.
    assert _recover_sid([EvA("1", 1100., "1", primary_deg=40.), EvA("2", 0., "2")], 1)["method"] == \
        "nearest_event_same_plane_other_projection"
    assert _recover_sid([EvA("1", 1100., "1", plane="B"), EvA("2", 0., "2")], 1) is None


def test_sid_sin_vecinos_de_la_misma_proyeccion():
    from dermadose.entrada.research_policy import _recover_sid

    @dataclasses.dataclass(frozen=True)
    class EvA:
        uid: str
        sid_mm: float
        timestamp: str
        primary_deg: float
        secondary_deg: float
        sod_mm: float = 810.
        plane: str = "A"

    # Caso real (HDD 18/09/2018, evento 93): angulación (-1°, -30°) usada solo en ese evento.
    eventos = [EvA("92", 1194.9, "20180918120613", 5., -4.), EvA("93", 0., "20180918120640", -1., -30.),
               EvA("94", 1122.2, "20180918120722", -1., -6.)]
    r = _recover_sid(eventos, 1)
    assert r["value_mm"] == 1194.9 and r["method"] == "nearest_event_same_plane_other_projection"
    assert r["range_of_nearby_values_mm"] == [1122.2, 1194.9]


def test_rellenar_huecos_de_todo_tipo():
    import math
    from dermadose.domain import IrradiationEvent
    from dermadose.entrada.huecos import rellenar, resumen

    def ev(i, **c):
        base = dict(uid=str(i), plane="A", ka_r_gy=0.01, kap_gy_m2=1e-4, kvp=80., filtration_mm_cu=0.1,
                    primary_deg=0., secondary_deg=0., table_mm=(0., 0., 0.), table_system="legacy",
                    sid_mm=1100., sod_mm=810., srp_mm=660., field_width_mm=200., field_height_mm=200.,
                    timestamp=f"202201010900{i:02d}", field_reference="detector")
        return IrradiationEvent(**{**base, **c})

    eventos = [ev(0), ev(1, sod_mm=None, srp_mm=0.), ev(2, primary_deg=None, secondary_deg=math.nan),
               ev(3, table_mm=None, kvp=None, filtration_mm_cu=None),
               ev(4, field_width_mm=None, field_height_mm=None, kap_gy_m2=None), ev(5, ka_r_gy=None), ev(6)]
    salida = rellenar(eventos, Equipo())
    assert salida[1].sod_mm == 810. and salida[1].srp_mm == 660.
    assert salida[2].primary_deg == 0. and salida[2].secondary_deg == 0.
    assert salida[3].table_mm == (0., 0., 0.) and salida[3].kvp == 80. and salida[3].filtration_mm_cu == 0.1
    assert salida[4].field_width_mm == 200.
    # Ka,r = KAP / (campo en el detector × (SRP/SID)²)
    assert math.isclose(salida[5].ka_r_gy, 1e-4 / (0.2 * 0.2 * (660 / 1100) ** 2))
    assert resumen(salida)["ka_r_gy"] == 1 and "recuperaciones" in salida[1].original
    # Sin otro evento ni perfil, el punto de referencia queda a 150 mm del isocentro.
    solo = rellenar([ev(0, srp_mm=None)], Equipo())
    assert solo[0].srp_mm == 660.
