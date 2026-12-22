"""Comprobación del entorno que usan los lanzadores de Windows (herramientas/entorno.py)."""
import importlib.util
import json
from pathlib import Path
import sysconfig
import venv

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("entorno", RAIZ / "herramientas" / "entorno.py")
entorno = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(entorno)


def _copia(tmp_path, nombre="copia"):
    raiz = tmp_path / nombre
    (raiz / "dermadose").mkdir(parents=True)
    (raiz / "dermadose" / "__init__.py").write_text("")
    (raiz / "pyproject.toml").write_text('[project]\nname = "dermadose"\ndependencies = ["numpy"]\n')
    return raiz


def _entorno_con_paquete(raiz, fuente):
    venv.create(raiz / ".venv", with_pip=False)
    python = entorno.python_del_entorno(raiz)
    purelib = sysconfig.get_path("purelib", vars={"base": str(raiz / ".venv"), "platbase": str(raiz / ".venv")})
    Path(purelib).mkdir(parents=True, exist_ok=True)
    (Path(purelib) / "dermadose_fuente.pth").write_text(str(fuente) + "\n")
    return python


def test_sin_entorno(tmp_path):
    assert entorno.estado(_copia(tmp_path))[0] == "falta"


def test_entorno_listo_y_dependencias_nuevas(tmp_path):
    raiz = _copia(tmp_path)
    _entorno_con_paquete(raiz, raiz)
    assert entorno.estado(raiz)[0] == "desactualizado"          # sin sello: instalación sin terminar
    (raiz / ".venv" / entorno.SELLO).write_text(json.dumps({"huella": entorno.huella(raiz)}))
    assert entorno.estado(raiz) == ("listo", "Entorno listo.")
    (raiz / "pyproject.toml").write_text('[project]\nname = "dermadose"\ndependencies = ["numpy", "plotly"]\n')
    assert entorno.estado(raiz)[0] == "desactualizado"


def test_entorno_que_carga_otra_copia(tmp_path):
    otra = _copia(tmp_path, "otra")
    raiz = _copia(tmp_path)
    _entorno_con_paquete(raiz, otra)
    (raiz / ".venv" / entorno.SELLO).write_text(json.dumps({"huella": entorno.huella(raiz)}))
    codigo, motivo = entorno.estado(raiz)
    assert codigo == "paquete_ajeno" and "otra" in motivo


def test_entorno_sin_paquete(tmp_path):
    raiz = _copia(tmp_path)
    venv.create(raiz / ".venv", with_pip=False)
    assert entorno.estado(raiz)[0] == "sin_paquete"


def test_huella_depende_de_la_carpeta(tmp_path):
    assert entorno.huella(_copia(tmp_path, "a")) != entorno.huella(_copia(tmp_path, "b"))
