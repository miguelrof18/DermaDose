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
    _maniqui(tmp_path, "AM", sexo="M", peso_kg=73, talla_cm=176)
    _maniqui(tmp_path, "AF", sexo="F", peso_kg=60, talla_cm=163)
    _maniqui(tmp_path, "AF_obesa", sexo="F", peso_kg=95, talla_cm=163)
    _maniqui(tmp_path, "Nino10", sexo=None, edad_min=5, edad_max=15, peso_kg=32, talla_cm=138)
    elegir = lambda **p: maniquies.elegir(p, [tmp_path])["nombre"]
    assert elegir(sexo="F", edad_anios=60, peso_kg=62, talla_cm=None) == "AF"
    assert elegir(sexo="F", edad_anios=60, peso_kg=90, talla_cm=None) == "AF_obesa"
    assert elegir(sexo="M", edad_anios=50, peso_kg=None, talla_cm=None) == "AM"
    assert elegir(sexo="M", edad_anios=10, peso_kg=30, talla_cm=None) == "Nino10"
    sin = maniquies.elegir({"sexo": None, "edad_anios": None, "peso_kg": None, "talla_cm": None}, [tmp_path])
    assert sin["nombre"] == "XCAT50" and sin["avisos"]


def test_xcat_en_catalogo():
    assert any(m["nombre"] == "XCAT50" for m in maniquies.catalogo())
