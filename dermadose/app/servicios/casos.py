"""Carpetas de casos y salas, perfiles asignados y opciones de cálculo."""

from functools import lru_cache
import json
from pathlib import Path

from pydicom import dcmread
from pydicom.uid import XRayRadiationDoseSRStorage

from dermadose.entrada.profile import GENERIC
from . import busqueda


# Las salas tienen una carpeta fija, junto al programa: DermaDose/salas/<sala>/<identificador>, con su
# registro (_salas) y su base (dermadose.sqlite). No depende de la carpeta de casos abierta.
# (Antes de esto, los procedimientos de sala iban a CARPETA_DE_TRABAJO/salas/<sala>/: se siguen encontrando.)
SALAS_DIR = "salas"
RESERVED = {"resultados", "acumulados", SALAS_DIR}


def rooms_root():
    """Carpeta fija de las salas (DERMADOSE_SALAS la cambia, para pruebas o instalaciones especiales)."""
    import os
    fixed = os.environ.get("DERMADOSE_SALAS")
    path = Path(fixed) if fixed else Path(__file__).resolve().parents[3] / SALAS_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def working_root(folder):
    """Carpeta de trabajo de un caso: la que lo contiene; para un procedimiento de sala, la carpeta de salas."""
    folder = Path(folder).resolve()
    room_dir = folder.parent
    if room_dir.parent == rooms_root():
        return room_dir.parent
    if room_dir.parent.name == SALAS_DIR and (room_dir.parent.parent / "_salas").is_dir():
        return room_dir.parent.parent
    return room_dir


def resolve_case(root, case_id):
    if case_id and case_id.startswith("sala:"):
        root, case_id = rooms_root(), case_id[5:]
    root = Path(root).resolve()
    if not case_id or case_id.startswith((".", "_")) or "/" in case_id or "\\" in case_id or case_id in RESERVED:
        raise PermissionError("Identificador de caso no permitido.")
    folder = root / case_id
    fixed = rooms_root()
    if not folder.is_dir():
        found = []
        for rooms in (root / SALAS_DIR, fixed):     # salas antiguas de la carpeta de trabajo y la carpeta fija
            if rooms.is_dir() and not rooms.is_symlink():
                found += [d / case_id for d in rooms.iterdir()
                          if d.is_dir() and not d.is_symlink() and not d.name.startswith(("_", ".")) and (d / case_id).is_dir()]
        if len(found) > 1:
            raise PermissionError(f"El identificador {case_id} está repetido en varias salas.")
        if found:
            folder = found[0]
    parent = folder.resolve().parent
    parent_ok = parent == root or parent.parent == fixed or (
        parent.parent == root / SALAS_DIR and parent.parent.parent == root)
    if not parent_ok or folder.is_symlink():
        raise PermissionError("El caso debe estar dentro de la carpeta de casos.")
    if not folder.is_dir():
        raise FileNotFoundError(f"No existe el caso {case_id}.")
    return folder


@lru_cache(maxsize=2048)
def header(path, modified, size):
    tags = ["PatientID", "SOPClassUID", "StudyDate", "ContentDate", "StudyDescription", "ProtocolName"]
    data = dcmread(path, stop_before_pixels=True, specific_tags=tags)
    if data.get("SOPClassUID") != XRayRadiationDoseSRStorage:
        raise ValueError(f"{path.name} no es un informe estructurado de dosis de rayos X.")
    return (str(data.get("StudyDate") or data.get("ContentDate") or ""),
            str(data.get("StudyDescription") or data.get("ProtocolName") or ""),
            busqueda.clave_paciente(data.get("PatientID")))


def cached(function, path):
    stat = path.stat()
    return function(path, stat.st_mtime_ns, stat.st_size)


# El maniquí ICRP va siempre con la cabeza en el borde de cabecera; se mueve con «Mover paciente».
RETIRED_OPTIONS = {"distancia_cabeza_mm"}
NUMERIC_OPTIONS = {
    "espesor_colchoneta_mm": ("--espesor-colchoneta-mm", 0),
    "distancia_hombros_mm": ("--distancia-hombros-mm", 0),
    "desplazamiento_lateral_mm": ("--desplazamiento-lateral-mm", None),
    "desplazamiento_longitudinal_mm": ("--desplazamiento-longitudinal-mm", None),
    "giro_deg": ("--giro-deg", None),
}
FLAGS = {"permitir_estimaciones": "--permitir-estimaciones", "sin_ajuste_apoyo": "--sin-ajuste-apoyo",
         "dispersion_fuera_campo": "--dispersion-fuera-campo", "rapido": "--rapido", "visor": "--visor"}
BUILTIN_PROFILES = Path(__file__).resolve().parents[3] / "equipos"


def offered_profiles(root=None):
    builtins = {p.name: p for p in sorted(BUILTIN_PROFILES.glob("*.json")) if p.name != "plantilla_equipo.json"}
    if not root:
        return {**builtins, GENERIC.name: GENERIC}
    from .perfiles import library, path_for
    own = {"biblioteca/" + p.name: p for p in library(root).glob("*.json")
           if not p.is_symlink() and not p.name.startswith("_")}
    distributed = {name: path_for(root, "distribuido/" + name) for name in builtins}
    return {**own, **distributed, GENERIC.name: GENERIC}


def profile_source(name, root=None):
    if not isinstance(name, str) or name not in offered_profiles(root):
        raise ValueError("Seleccione un perfil de equipo disponible.")
    if name.startswith("biblioteca/"):
        from .perfiles import path_for, read, ProfileInvalid
        item = read(root, name)
        if item["validacion"]["errores"]:
            raise ProfileInvalid(item["validacion"])
        return path_for(root, name)
    return offered_profiles(root)[name]


def independent_profile(source, destination, data=None):
    """Copiar las tablas como recurso inmutable antes de publicar el JSON."""
    import shutil
    from uuid import uuid4
    from dermadose.entrada.profile import PACKAGE_DATA
    edited = data is not None
    data = read_object(source) if data is None else data
    dataset = data.get("beam", {}).get("spectral_dataset")
    if not dataset and not edited:
        return source.read_bytes()
    if not dataset:
        return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    original_tables = source.parent / dataset
    if original_tables.is_symlink():
        raise PermissionError("Las tablas no pueden ser un enlace externo.")
    tables = original_tables.resolve()
    if not any(tables.is_relative_to(base.resolve()) for base in (source.parent, PACKAGE_DATA)):
        raise PermissionError("Las tablas deben pertenecer al perfil o a los datos distribuidos.")
    if not (tables / "metadata.json").is_file() or any(p.is_symlink() for p in tables.rglob("*")):
        raise ValueError("Las tablas espectrales no están completas o contienen enlaces.")
    name = "_tablas_perfil_" + uuid4().hex
    target = destination / name
    try:
        shutil.copytree(tables, target)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    data["beam"]["spectral_dataset"] = name
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def assignment_directory(folder):
    from hashlib import sha256
    import os

    from ..rutas import extended_path

    root = extended_path(Path(folder).parent.resolve())
    key = sha256(os.path.normcase(folder.name).encode("utf-8")).hexdigest()
    directory = root / "_perfiles_casos" / key
    if directory.resolve() != directory:
        raise PermissionError("Los perfiles de los casos deben estar en la carpeta de trabajo.")
    return directory


def assigned_profile(folder):
    """Resolver una versión propia del caso o la versión común, sin mover sus entradas."""
    from uuid import UUID

    marker = read_object(case_file(folder, "_dermadose_sala.json"))
    if marker:
        revision = UUID(marker["version"]).hex
        path = working_root(folder) / "_salas" / revision / "equipo.json"
        identifier = None
    else:
        directory = assignment_directory(folder)
        record = read_object(case_file(directory, "asignacion.json"))
        if not record:
            return None, None
        revision = UUID(record["revision"]).hex
        path = case_file(directory / revision, record["archivo"])
        identifier = record["perfil"]
    if path.resolve() != path or not path.is_file():
        raise FileNotFoundError("No se encuentra la versión del perfil asignada al caso.")
    return path, identifier


def case_file(folder, name):
    path = folder / name
    if path.resolve().parent != folder or path.is_symlink():
        raise PermissionError("El fichero debe pertenecer al caso.")
    return path


def read_object(path):
    if not path.exists():
        return {}
    content = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(content, dict):
        raise ValueError(f"{path.name} debe contener un objeto JSON.")
    return content


def atomic_bytes(path, content):
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def option_args(values):
    import math

    if isinstance(values, dict):
        # Opciones retiradas que pueden quedar en casos guardados: se ignoran.
        values = {k: v for k, v in values.items() if k not in RETIRED_OPTIONS}
    if not isinstance(values, dict) or set(values) - (NUMERIC_OPTIONS.keys() | FLAGS.keys() | {"evento_referencia", "informe"}):
        raise ValueError("Hay opciones de cálculo desconocidas.")
    args = []
    if "informe" in values:
        if type(values["informe"]) is not bool:
            raise ValueError("Valor no válido para informe.")
        args.append("--informe" if values["informe"] else "--sin-informe")
    for key, (flag, minimum) in NUMERIC_OPTIONS.items():
        if key in values and values[key] != "":
            if isinstance(values[key], bool):
                raise ValueError(f"Valor no válido para {key}.")
            number = float(values[key])
            if not math.isfinite(number) or (minimum is not None and number < minimum):
                raise ValueError(f"Valor no válido para {key}.")
            args.extend((flag, str(number)))
    for key, flag in FLAGS.items():
        if key in values and type(values[key]) is not bool:
            raise ValueError(f"Valor no válido para {key}.")
        if values.get(key, False):
            args.append(flag)
    event = str(values.get("evento_referencia", ""))
    if event:
        if event not in {"kerma_weighted", "first", "max_kerma"} and not (event.isascii() and event.isdecimal() and int(event) > 0):
            raise ValueError("Evento de referencia no válido.")
        args.extend(("--evento-referencia", event))
    return args


def write_object(path, data):
    atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
