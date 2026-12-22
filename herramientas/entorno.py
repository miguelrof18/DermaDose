"""Preparar y comprobar el entorno de Python de DermaDose.

Solo usa la biblioteca estándar, para poder ejecutarse con cualquier Python 3.10 o posterior
antes de que exista el entorno. Lo usan INSTALAR_DERMADOSE.bat y EJECUTAR_DERMADOSE.bat:

    python herramientas/entorno.py comprobar          0 si el entorno está listo; si no, dice por qué
    python herramientas/entorno.py instalar           crea o repara .venv e instala DermaDose
    python herramientas/entorno.py instalar --recrear borra .venv y lo crea de nuevo
    python herramientas/entorno.py acceso-directo     acceso directo en el escritorio (Windows)

El entorno se da por bueno si su Python arranca, pertenece a la carpeta .venv de esta copia,
importa DermaDose desde esta misma carpeta y se instaló con el pyproject.toml actual. Así se
detectan los entornos copiados o movidos desde otro ordenador o carpeta (sus rutas internas
siguen apuntando al sitio original) y las dependencias nuevas que llegan con una actualización.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

RAIZ = Path(__file__).resolve().parents[1]
MINIMO = (3, 10)
SELLO = "dermadose_entorno.json"


def python_del_entorno(raiz=RAIZ):
    carpeta = Path(raiz) / ".venv"
    return carpeta / "Scripts" / "python.exe" if os.name == "nt" else carpeta / "bin" / "python"


def huella(raiz=RAIZ):
    """Lo que obliga a reinstalar si cambia: las dependencias y la carpeta del programa."""
    datos = (Path(raiz) / "pyproject.toml").read_bytes() + str(Path(raiz).resolve()).encode()
    return hashlib.sha256(datos).hexdigest()


def _mismo(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def _dentro(ruta, carpeta):
    ruta, carpeta = (os.path.normcase(str(Path(p).resolve())) for p in (ruta, carpeta))
    return ruta == carpeta or ruta.startswith(carpeta.rstrip("\\/") + os.sep)


def estado(raiz=RAIZ):
    """(código, motivo). Código «listo» o el problema; el motivo lo explica en una frase."""
    raiz = Path(raiz)
    python = python_del_entorno(raiz)
    if not python.is_file():
        return "falta", "No hay entorno de Python (.venv): hay que instalar DermaDose."
    sonda = ("import importlib.util, json, sys; e = importlib.util.find_spec('dermadose'); "
             "print(json.dumps({'prefix': sys.prefix, 'version': list(sys.version_info[:2]), "
             "'paquete': e.origin if e else None}))")
    try:
        salida = subprocess.run([str(python), "-c", sonda], capture_output=True, text=True, timeout=60,
                                cwd=str(Path.home()))
        info = json.loads(salida.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return "roto", "El entorno .venv no arranca (Python desinstalado o carpeta copiada de otro equipo)."
    if not _mismo(info["prefix"], raiz / ".venv"):
        return "otra_carpeta", "El entorno .venv se creó en otra carpeta y no es válido aquí."
    if tuple(info["version"]) < MINIMO:
        return "python_antiguo", "El entorno usa Python %d.%d; DermaDose necesita 3.10 o posterior." % tuple(info["version"])
    if not info["paquete"]:
        return "sin_paquete", "DermaDose no está instalado en el entorno."
    if not _dentro(info["paquete"], raiz / "dermadose"):
        return "paquete_ajeno", f"El entorno carga DermaDose de otra carpeta ({Path(info['paquete']).parent})."
    try:
        sello = json.loads((raiz / ".venv" / SELLO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sello = {}
    if sello.get("huella") != huella(raiz):
        return "desactualizado", "Hay dependencias nuevas o la instalación no terminó: hay que actualizar el entorno."
    return "listo", "Entorno listo."


def _pip(python, *args):
    orden = [str(python), "-m", "pip", "--disable-pip-version-check", *args]
    print(">", " ".join(orden[2:]), flush=True)
    return subprocess.run(orden, cwd=str(RAIZ)).returncode


def instalar(recrear=False, raiz=RAIZ):
    raiz = Path(raiz)
    carpeta = raiz / ".venv"
    if sys.version_info[:2] < MINIMO:
        raise SystemExit("Este Python es %d.%d; hace falta 3.10 o posterior." % sys.version_info[:2])
    if _dentro(sys.prefix, carpeta) and sys.prefix != sys.base_prefix:
        raise SystemExit("Ejecute la instalación con el Python del sistema, no con el de .venv "
                         "(INSTALAR_DERMADOSE.bat lo hace solo).")
    codigo, motivo = estado(raiz)
    if codigo == "listo" and not recrear:
        print("El entorno ya está listo; no hay nada que instalar.")
        return 0
    print(motivo, flush=True)
    python = python_del_entorno(raiz)
    if carpeta.exists() and (recrear or codigo in ("falta", "roto", "otra_carpeta", "python_antiguo")):
        if not (carpeta / "pyvenv.cfg").is_file():
            raise SystemExit(f"{carpeta} existe pero no es un entorno de Python. Renómbrela y vuelva a instalar.")
        print("Se borra el entorno anterior (.venv) para crearlo de nuevo...", flush=True)
        shutil.rmtree(carpeta)
    if not python.is_file():
        print(f"Creando el entorno con Python {sys.version.split()[0]} ({sys.executable})...", flush=True)
        venv.create(carpeta, with_pip=True)
    (carpeta / SELLO).unlink(missing_ok=True)
    _pip(python, "install", "--upgrade", "pip")   # un pip antiguo puede no encontrar las ruedas actuales
    print("Instalando DermaDose y sus dependencias (la primera vez tarda unos minutos)...", flush=True)
    if _pip(python, "install", "-e", str(raiz)):
        raise SystemExit("No se pudo instalar DermaDose. Compruebe la conexión a Internet y el mensaje anterior.")
    (carpeta / SELLO).write_text(json.dumps({"huella": huella(raiz), "python": sys.version.split()[0]}),
                                 encoding="utf-8")
    codigo, motivo = estado(raiz)
    if codigo != "listo":
        raise SystemExit(f"La instalación terminó, pero el entorno no está listo: {motivo}")
    print("DermaDose está instalado.")
    return 0


def acceso_directo(raiz=RAIZ):
    """Acceso directo «DermaDose» en el escritorio que abre EJECUTAR_DERMADOSE.bat."""
    if os.name != "nt":
        print("El acceso directo solo se crea en Windows.")
        return 0
    destino = Path(raiz).resolve() / "EJECUTAR_DERMADOSE.bat"
    guion = (
        "$e = [Environment]::GetFolderPath('Desktop'); "
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $e 'DermaDose.lnk')); "
        "$s.TargetPath = $env:DD_DESTINO; $s.WorkingDirectory = $env:DD_CARPETA; "
        "$s.Description = 'Abrir DermaDose'; $s.Save(); Write-Output (Join-Path $e 'DermaDose.lnk')"
    )
    entorno = {**os.environ, "DD_DESTINO": str(destino), "DD_CARPETA": str(destino.parent)}
    salida = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", guion],
                            capture_output=True, text=True, env=entorno)
    if salida.returncode:
        print("No se pudo crear el acceso directo:", salida.stderr.strip())
        return 1
    print("Acceso directo creado:", salida.stdout.strip())
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ordenes = parser.add_subparsers(dest="orden", required=True)
    ordenes.add_parser("comprobar")
    orden = ordenes.add_parser("instalar")
    orden.add_argument("--recrear", action="store_true", help="borrar .venv y crearlo de nuevo")
    ordenes.add_parser("acceso-directo")
    args = parser.parse_args(argv)
    if args.orden == "comprobar":
        codigo, motivo = estado()
        print(motivo)
        return 0 if codigo == "listo" else 1
    if args.orden == "instalar":
        return instalar(args.recrear)
    return acceso_directo()


if __name__ == "__main__":
    sys.exit(main())
