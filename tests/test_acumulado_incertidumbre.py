"""Dosis acumulada por paciente, migración de la base e incertidumbre del informe (1.3.0)."""
import json
import sqlite3

import numpy as np
import pytest

from dermadose.acumulado import acumular, main
from dermadose.calculo.incertidumbre import budget, surface_kind
from dermadose.salida.base_datos import COLUMNAS_CASO, _conectar, clave_paciente


def _caso(tmp, nombre, dosis, vertices=None):
    carpeta = tmp/nombre/"resultados"
    carpeta.mkdir(parents=True)
    v = vertices if vertices is not None else np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [10, 10, 0]], float)
    np.savez_compressed(carpeta/"mapa_dosis.npz", dose_gy=np.asarray(dosis, np.float32), format=np.asarray("dermadose-map-2"),
                        vertices_mm=v.astype(np.float32), faces=np.array([[0, 1, 2], [1, 3, 2]], np.int32))
    return carpeta


def _base(tmp, filas):
    base = tmp/"db.sqlite"
    con = _conectar(base)
    for caso_id, fecha, malla, carpeta, psd in filas:
        con.execute("INSERT INTO casos (caso_id, carpeta, fecha_procedimiento, paciente_clave, malla_sha256, psd_gy) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (caso_id, str(carpeta), fecha, clave_paciente("P1"), malla, psd))
    con.commit(); con.close()
    return base


def test_clave_seudonima():
    assert clave_paciente("") is None and clave_paciente(None) is None
    assert clave_paciente("123") == clave_paciente(" 123 ") != clave_paciente("124")
    assert "123" not in clave_paciente("123")


def test_suma_cara_a_cara_y_ventana(tmp_path):
    a = _caso(tmp_path, "a", [1.0, 0.5]); b = _caso(tmp_path, "b", [1.5, 0.2]); c = _caso(tmp_path, "c", [9.0, 9.0])
    base = _base(tmp_path, [("a", "2026-11-01", "m", a, 1.0), ("b", "2026-12-01", "m", b, 1.5),
                            ("c", "2026-06-01", "m", c, 9.0)])   # fuera de la ventana de 60 días
    r = acumular(base, clave_paciente("P1"), 60, salida=tmp_path/"out")
    assert r["n_procedimientos"] == 2 and r["mapas_sumados_cara_a_cara"]
    assert r["psd_acumulada_gy"] == pytest.approx(2.5)
    assert r["suma_psd_gy"] == pytest.approx(2.5)
    assert r["grupos_por_superficie"][0]["area_2gy_cm2"] == pytest.approx(0.5)   # una cara de 50 mm²
    todo = acumular(base, clave_paciente("P1"), salida=tmp_path/"todo")   # por defecto, todo el histórico
    assert todo["n_procedimientos"] == 3 and todo["psd_acumulada_gy"] == pytest.approx(11.5)
    guardado = np.load(tmp_path/"out"/"mapa_dosis_acumulada.npz")
    assert guardado["dose_gy"].tolist() == pytest.approx([2.5, 0.7])
    assert json.loads((tmp_path/"out"/"acumulado.json").read_text())["n_procedimientos"] == 2


def test_superficies_distintas_dan_cota(tmp_path):
    a = _caso(tmp_path, "a", [1.0, 0.5]); b = _caso(tmp_path, "b", [0.2, 1.5])
    base = _base(tmp_path, [("a", "2026-11-20", "tc1", a, 1.0), ("b", "2026-12-01", "tc2", b, 1.5)])
    r = acumular(base, clave_paciente("P1"), 60, salida=tmp_path/"out")
    assert not r["mapas_sumados_cara_a_cara"] and r["psd_acumulada_gy"] is None
    assert r["suma_psd_gy"] == pytest.approx(2.5)


def test_cli_caso_sin_paciente(tmp_path, capsys):
    base = tmp_path/"db.sqlite"
    con = _conectar(base); con.execute("INSERT INTO casos (caso_id, carpeta) VALUES ('x', '.')"); con.commit(); con.close()
    assert main(["--base", str(base), "--caso", "x"]) == 2
    assert "identificador del paciente" in capsys.readouterr().err


def test_migracion_de_base_antigua(tmp_path):
    base = tmp_path/"vieja.sqlite"
    con = sqlite3.connect(base)
    con.execute("CREATE TABLE casos (caso_id TEXT PRIMARY KEY, carpeta TEXT, psd_gy REAL)")
    con.commit(); con.close()
    _conectar(base).close()
    columnas = {f[1] for f in sqlite3.connect(base).execute("PRAGMA table_info(casos)")}
    assert set(COLUMNAS_CASO) <= columnas


def test_incertidumbre_perfil_sala():
    config = {"_profile": {"assumed_fields": ["table.mattress.density_g_cm3"]}}
    r = budget(config, "maniqui", 0.453)
    assert r["calibracion_medida"] and r["psd_p2_5_gy"] < 0.453 < r["psd_p97_5_gy"]
    sin = budget({"_profile": {"assumed_fields": ["calibration.cf"]}}, "maniqui", 0.453)
    assert not sin["calibracion_medida"] and sin["u_pct"] > r["u_pct"]
    assert surface_kind({"mesh_choice": "patient_stl"}) == "tc" and surface_kind({}) == "maniqui"


def test_aportes_corresponden_al_mismo_punto(tmp_path):
    a = _caso(tmp_path, "a", [1., .5])
    b = _caso(tmp_path, "b", [.2, 1.5])
    base = _base(tmp_path, [("a", "2026-01-01", "m", a, 1.), ("b", "2026-01-02", "m", b, 1.5)])
    result = acumular(base, clave_paciente("P1"), salida=tmp_path/"out")
    assert result["psd_acumulada_gy"] == pytest.approx(2.)
    assert result["suma_psd_gy"] == pytest.approx(2.5)
    assert [r["aporte_maximo_gy"] for r in result["procedimientos"]] == pytest.approx([.5, 1.5])
    group, = result["grupos_por_superficie"]
    assert group["area_irradiada_cm2"] == pytest.approx(1.)
    assert group["dosis_media_gy"] == pytest.approx(1.6)


def test_procedimiento_sin_resultados_se_omite(tmp_path):
    a = _caso(tmp_path, "a", [1.0, 0.5]); b = _caso(tmp_path, "b", [1.5, 0.2])
    base = _base(tmp_path, [("a", "2026-11-20", "m", a, 1.0), ("b", "2026-12-01", "m", b, 1.5),
                            ("borrado", "2026-10-01", "m", tmp_path/"borrado"/"resultados", 9.0)])
    r = acumular(base, clave_paciente("P1"), salida=tmp_path/"out")
    assert r["n_procedimientos"] == 2 and r["psd_acumulada_gy"] == pytest.approx(2.5)
    assert [o["caso_id"] for o in r["omitidos"]] == ["borrado"] and "borrado" in r["nota"]


def test_mismo_procedimiento_en_dos_carpetas_cuenta_una_vez(tmp_path):
    """El RDSR del ejemplo importado también en una sala es el mismo procedimiento: no se suma dos veces."""
    a = _caso(tmp_path, "ejemplo", [1.0, 0.5]); b = _caso(tmp_path, "sala-x", [1.0, 0.5]); c = _caso(tmp_path, "otro", [0.4, 0.1])
    base = _base(tmp_path, [("ejemplo", "2025-01-23", "m", a, 1.0), ("sala-x", "2025-01-23", "m", b, 1.0),
                            ("otro", "2025-03-01", "m", c, 0.4)])
    con = sqlite3.connect(base)
    con.execute("UPDATE casos SET rdsr_sha256='h1' WHERE caso_id IN ('ejemplo','sala-x')")
    con.execute("UPDATE casos SET rdsr_sha256='h2' WHERE caso_id='otro'")
    con.commit(); con.close()
    r = acumular(base, clave_paciente("P1"), salida=tmp_path/"out", preferir="sala-x")
    assert r["n_procedimientos"] == 2 and r["psd_acumulada_gy"] == pytest.approx(1.4)
    assert r["duplicados"] == {"sala-x": ["ejemplo"]} and "ejemplo" in r["nota"]
