import json

import pytest

from dermadose.entrada.paciente import datos_paciente, edad_anios, sexo
from dermadose.geometria import maniquies


def test_conversiones():
    assert sexo("Mujer") == "F" and sexo("M") == "M" and sexo("varón") == "M" and sexo("") is None
    assert edad_anios("045Y") == 45 and edad_anios("6M") == 0.5 and edad_anios(63) == 63.0
    assert edad_anios("62 años") == 62


def test_datos_informe_prevalece_sin_rdsr():
    p = datos_paciente(None, {"sexo": "F", "edad": "70", "peso": "58,5", "talla": 160})
    assert (p["sexo"], p["edad_anios"], p["peso_kg"], p["talla_cm"]) == ("F", 70., 58.5, 160.)
    assert p["origen"]["peso_kg"] == "datos_informe.json"


def _maniqui(carpeta, nombre, **m):
    (carpeta / f"{nombre}.stl").write_text("solid x\nendsolid x\n")
    (carpeta / f"{nombre}.json").write_text(json.dumps(
        {"length_unit": "mm", "coordinate_system": "LPS", "posterior_shoulder_midline_mm": [0, 0, 0],
         "maniqui": {"nombre": nombre, **m}}))


def test_eleccion(tmp_path):
    _maniqui(tmp_path, "AM", sexo="M", peso_kg=74, talla_cm=176)
    _maniqui(tmp_path, "AF", sexo="F", peso_kg=62, talla_cm=163)
    _maniqui(tmp_path, "AF_obesa", sexo="F", peso_kg=95, talla_cm=163)
    _maniqui(tmp_path, "Nino10", sexo=None, edad_min=5, edad_max=15, peso_kg=32, talla_cm=138)
    elegir = lambda **p: maniquies.elegir(p, [tmp_path])["nombre"]
    assert elegir(sexo="F", edad_anios=60, peso_kg=62, talla_cm=None) == "AF"
    assert elegir(sexo="F", edad_anios=60, peso_kg=90, talla_cm=None) == "AF_obesa"
    assert elegir(sexo="M", edad_anios=50, peso_kg=74, talla_cm=None) == "AM"
    assert elegir(sexo="M", edad_anios=10, peso_kg=30, talla_cm=None) == "Nino10"
    sin = maniquies.elegir({"sexo": None, "edad_anios": None, "peso_kg": None, "talla_cm": None}, [tmp_path])
    assert sin["nombre"] == "ICRP145_AM" and sin["avisos"]


def test_catalogo_icrp_sin_xcat():
    nombres = {m["nombre"] for m in maniquies.catalogo()}
    assert nombres == {"ICRP145_AM", "ICRP145_AF"}
    assert maniquies.elegir({"sexo": "F", "edad_anios": None, "peso_kg": None, "talla_cm": None})["nombre"] == "ICRP145_AF"
    assert maniquies.elegir({"sexo": "M", "edad_anios": None, "peso_kg": None, "talla_cm": None})["nombre"] == "ICRP145_AM"


def test_colchoneta_conserva_masa_por_area():
    from dermadose.haz.table_attenuation import mattress_transmission, transmission
    libre = float(mattress_transmission(6.32, 65, .05))
    comprimida = float(transmission(6.32, 39, density_g_cm3=.05*65/39, material="polyurethane"))
    assert abs(libre - comprimida) < 1e-12 and 0.9 < libre < 0.96
    assert 0.80 < float(transmission(6.32, 6.)) < 0.83


def test_modelos_de_mesa():
    import copy, json
    from pathlib import Path
    from dermadose.entrada.profile import to_internal
    from dermadose.domain import InputError
    from dermadose.entrada.config import Factor
    from dermadose.haz.table_attenuation import expand_table_attenuation, delorenzo_angle
    base = json.load(open("equipos/azurion_hemodinamica_1.json"))
    t = {}
    for m in ("chr", "delorenzo"):
        d = copy.deepcopy(base); d["table"]["transmission"]["model"] = m
        i = to_internal(d, Path("equipos")); expand_table_attenuation(i, Path("equipos"))
        f = Factor.from_dict("table_total", i["factors"]["table_total"])
        t[m] = lambda **c: float(f.evaluate(**{"kvp": 70, "filtration_mm_cu": .4, "table_angle_deg": 0.,
                                                "field_area_cm2": 300., **c}))
        t[m] = (t[m](), t[m](field_area_cm2=100.), t[m](field_area_cm2=5e4))
    # 4 mm de carbono + 65 mm de colchoneta (0,05 g/cm3) a 70 kV y 0,4 mm Cu: T0 ≈ 0,816
    assert abs(t["chr"][0] - .816) < 2e-3 and t["chr"][0] == t["chr"][1]
    with pytest.raises(InputError, match="transmission.model"):     # chr_campo ya no existe
        d = copy.deepcopy(base); d["table"]["transmission"]["model"] = "chr_campo"; to_internal(d, Path("equipos"))
    assert abs(t["delorenzo"][0] - .848) < 2e-3
    assert abs(float(delorenzo_angle(85.)) - float(delorenzo_angle(80.))) < 1e-12   # sin salto a 1


def test_perfil_generico_aluminio():
    import json
    from dermadose import DATA_DIR
    from pathlib import Path
    g = json.loads((Path(DATA_DIR)/"perfil_generico.json").read_text())
    assert g["beam"]["fixed_filtration_mm_al"] == 3.1
    from dermadose.entrada.profile import to_internal
    assert "aluminium_fallback" not in g["dosimetry"]
    assert to_internal(g)["surface_factors"]["aluminium_fallback"] == "nearest_family"
    g["dosimetry"]["aluminium_fallback"] = "none"
    assert to_internal(g)["surface_factors"]["aluminium_fallback"] == "nearest_family"
