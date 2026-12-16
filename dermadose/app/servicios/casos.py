"""Descubrimiento de casos y comprobación de sus entradas."""

from functools import lru_cache
import json
from pathlib import Path

from pydicom import dcmread
from pydicom.uid import XRayRadiationDoseSRStorage

from dermadose.entrada.profile import GENERIC, is_simple_profile, to_internal
from dermadose.salida.archivos import AUDITORIA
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


@lru_cache(maxsize=2048)
def profile(path, modified, size):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if is_simple_profile(data):
        to_internal(data, path.parent)
        return True
    if isinstance(data, dict) and {"version", "manufacturer", "model", "geometry", "factors"} <= data.keys():
        return True
    return False


def cached(function, path):
    stat = path.stat()
    return function(path, stat.st_mtime_ns, stat.st_size)


def inspect_case(folder, matches=(), stored=None):
    row = {"id": folder.name, "estado": "incompleto", "motivo": "", "fecha": "", "procedimiento": "",
           "tiene_informe": has_report(folder)}
    if matches:
        row["coincidencia_paciente"] = stored in matches
    try:
        entries = [p for p in folder.iterdir() if p.is_file()]
        reports = [p for p in entries if p.suffix.lower() == ".dcm"]
        if len(reports) != 1:
            raise ValueError("Se necesita un único fichero RDSR .dcm.")
        if any(path.resolve().parent != folder for path in entries):
            raise PermissionError("Los ficheros de entrada deben estar dentro del caso.")
        row["fecha"], row["procedimiento"], key = cached(header, reports[0])
        if matches:
            try:
                manual = read_object(case_file(folder, "datos_informe.json")).get("paciente")
            except (OSError, ValueError):
                manual = None
            row["coincidencia_paciente"] = (busqueda.clave_paciente(manual) or key or stored) in matches
        profiles = profile_candidates(folder)
        if not profiles:
            raise ValueError("Abre el caso y selecciona un perfil de equipo.")
        if len(profiles) != 1 or not cached(profile, profiles[0][0]):
            raise ValueError("Se necesita un único perfil de equipo válido.")
        row["estado"] = ("calculado" if any((folder / "resultados" / name).is_file()
                         for name in (f"{AUDITORIA}/resultados.json.gz", "resultados.json.gz", "resultados.json")) else "listo")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        row["motivo"] = str(exc)
    return row


def has_report(folder):
    # La misma validación que al servir el PDF, incluso si faltan entradas del caso.
    from .resultados import artifact

    try:
        artifact(working_root(folder), folder.name, "informe.pdf")
    except (OSError, ValueError):
        return False
    return True


def list_cases(root, search=""):
    matches = busqueda.terms(search)
    stored = busqueda.registered(root) if matches else {}
    root = Path(root).resolve()
    rows = []
    for path in root.iterdir():
        if path.name.startswith((".", "_")) or path.name in RESERVED:
            continue
        if path.is_dir() and not path.is_symlink() and path.resolve().parent == root:
            if not (path / "_dermadose_sala.json").is_file():
                rows.append(inspect_case(path, matches, stored.get(path.name)) if matches else inspect_case(path))
    return sorted(rows, key=lambda row: (row["fecha"], row["id"].casefold()), reverse=True)


REPORT_FIELDS = ("paciente", "sexo", "edad", "peso", "talla", "procedimiento", "nrd", "region", "medico", "sala", "centro")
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


def assignment_directory(folder, create=False):
    from hashlib import sha256
    import os

    from ..rutas import extended_path

    root = extended_path(Path(folder).parent.resolve())
    key = sha256(os.path.normcase(folder.name).encode("utf-8")).hexdigest()
    directory = root / "_perfiles_casos" / key
    if directory.resolve() != directory:
        raise PermissionError("Los perfiles de los casos deben estar en la carpeta de trabajo.")
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def assign_profile(folder, identifier, source):
    from tempfile import TemporaryDirectory
    from uuid import uuid4

    directory = assignment_directory(folder, create=True)
    revision = uuid4().hex
    with TemporaryDirectory(prefix=".perfil-", dir=directory) as pending:
        stage = Path(pending) / "perfil"
        stage.mkdir()
        (stage / source.name).write_bytes(independent_profile(source, stage))
        stage.rename(directory / revision)
    write_object(case_file(directory, "asignacion.json"),
                 {"perfil": identifier, "revision": revision, "archivo": source.name})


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


def report_values(values):
    if not isinstance(values, dict) or set(values) - set(REPORT_FIELDS):
        raise ValueError("Hay campos de informe desconocidos.")
    result = {}
    for key, value in values.items():
        if isinstance(value, str) and not value.strip():
            continue
        if key in {"edad", "peso", "talla"}:
            import math
            number = float(value)
            if not math.isfinite(number) or number < 0 or (key != "edad" and number == 0):
                raise ValueError(f"Revise el valor de {key}.")
            result[key] = number
        elif isinstance(value, str) and len(value) <= 500:
            if key == "sexo" and value not in {"H", "M"}:
                raise ValueError("Seleccione H o M para el sexo.")
            if key == "nrd" and value not in {"coronariografía", "ICP"}:
                raise ValueError("Seleccione coronariografía o ICP para el NRD.")
            result[key] = value.strip()
        else:
            raise ValueError(f"Revise el valor de {key}.")
    return result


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
        if values.get(key, key == "visor"):
            args.append(flag)
    event = str(values.get("evento_referencia", ""))
    if event:
        if event not in {"kerma_weighted", "first", "max_kerma"} and not (event.isascii() and event.isdecimal() and int(event) > 0):
            raise ValueError("Evento de referencia no válido.")
        args.extend(("--evento-referencia", event))
    return args


def write_object(path, data):
    atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def rdsr_summary(payload):
    from io import BytesIO
    from pydicom.errors import InvalidDicomError
    from dermadose.entrada.rdsr import descendants, concept, scalar

    try:
        data = dcmread(BytesIO(payload), stop_before_pixels=True)
    except InvalidDicomError as exc:
        raise ValueError("El fichero no es un DICOM válido.") from exc
    if data.get("SOPClassUID") != XRayRadiationDoseSRStorage:
        raise ValueError("El DICOM no es un informe estructurado de dosis de rayos X (RDSR).")
    events = [node for node in descendants(data) if concept(node) == ("DCM", "113706")]
    totals = {}
    for key, code in (("kerma_gy", "ka_r_gy"), ("pka_gy_m2", "kap_gy_m2")):
        values = [scalar(node, code)[0] for node in events]
        totals[key] = sum(values) if values and all(value is not None for value in values) else None
    return {"fecha": str(data.get("StudyDate") or data.get("ContentDate") or ""),
            "procedimiento": str(data.get("StudyDescription") or data.get("ProtocolName") or ""),
            "fabricante": str(data.get("Manufacturer") or ""), "modelo": str(data.get("ManufacturerModelName") or ""),
            "tiene_identificador": bool(data.get("PatientID")), "eventos": len(events), **totals}


def decode_report(value):
    import base64
    import binascii

    if not isinstance(value, str):
        raise ValueError("Seleccione el fichero RDSR.")
    try:
        return base64.b64decode(value, validate=True)
    except binascii.Error as exc:
        raise ValueError("No se pudo leer el fichero RDSR.") from exc


def create_case(root, data):
    import re
    from tempfile import TemporaryDirectory
    from dermadose.app.trabajos import JobConflict

    root = Path(root).resolve()
    name = data.get("nombre")
    if not isinstance(name, str):
        raise ValueError("Indique un nombre para el caso.")
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip().rstrip(". ")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if (not name or name.startswith((".", "_")) or len(name) > 100 or
            name.split(".")[0].upper() in reserved or name.casefold() in RESERVED):
        raise ValueError("Indique un nombre de carpeta válido.")
    target = root / name
    try:
        in_room = resolve_case(root, name) != target
    except (FileNotFoundError, PermissionError):
        in_room = False
    if target.exists() or target.is_symlink() or in_room:
        raise JobConflict("Ya existe un caso con ese nombre (también se comprueban los procedimientos de las salas).")
    payload = decode_report(data.get("rdsr"))
    rdsr_summary(payload)
    source = profile_source(data.get("perfil"), root)
    report = report_values(data.get("datos_informe", {}))
    with TemporaryDirectory(prefix="._dermadose_", dir=root) as temporary:
        stage = Path(temporary) / "caso"
        stage.mkdir()
        (stage / "rdsr.dcm").write_bytes(payload)
        if report:
            write_object(stage / "datos_informe.json", report)
        # Reserve the name before moving files, including on Windows.
        try:
            target.mkdir(exist_ok=False)
        except FileExistsError as exc:
            raise JobConflict("Ya existe un caso con ese nombre.") from exc
        moved = []
        try:
            for path in stage.iterdir():
                destination = target / path.name
                path.replace(destination)
                moved.append(destination)
            assign_profile(target, data["perfil"], source)
        except OSError:
            for path in moved:
                if path.is_dir():
                    import shutil
                    shutil.rmtree(path)
                else:
                    path.unlink()
            target.rmdir()
            raise
    return detail(target)


def detail(folder):
    from dermadose.entrada.paciente import datos_paciente
    from dermadose.geometria.maniquies import elegir

    reports = sorted(folder.glob("*.dcm"))
    rdsr = case_file(folder, reports[0].name) if len(reports) == 1 else None
    report = read_object(case_file(folder, "datos_informe.json"))
    try:
        patient = datos_paciente(rdsr if rdsr and cached(header, rdsr) else None, report)
    except (OSError, ValueError):
        patient = datos_paciente(None, report)
    try:
        model = elegir(patient)
        phantom = {"nombre": model["nombre"], "criterios": model["criterios"], "avisos": model["avisos"]}
    except ValueError as exc:
        phantom = {"avisos": [str(exc)]}
    profiles = [path.name for path, _ in profile_candidates(folder)]
    _, selected_profile = assigned_profile(folder)
    mesa, factors = case_equipment(folder)
    return {**inspect_case(folder), "rdsr": [p.name for p in reports], "perfiles": profiles, "perfil_asignado": selected_profile,
            "datos_informe": report, "sugerencias": {key: patient.get(source) for key, source in (("sexo", "sexo"), ("edad", "edad_anios"),
                            ("peso", "peso_kg"), ("talla", "talla_cm"))},
            "opciones": read_object(case_file(folder, "_dermadose_app.json")), "maniqui": phantom,
            "mesa": mesa, "factores": factors}


def replace_input(folder, data):
    if "rdsr" in data and "perfil" not in data:
        candidates = sorted(folder.glob("*.dcm"))
        if len(candidates) > 1:
            raise ValueError("Hay varios DICOM. Deje un único fichero RDSR en la carpeta antes de sustituirlo.")
        payload = decode_report(data["rdsr"])
        rdsr_summary(payload)
        atomic_bytes(case_file(folder, candidates[0].name if candidates else "rdsr.dcm"), payload)
    elif "perfil" in data and "rdsr" not in data:
        source = profile_source(data["perfil"], working_root(folder))
        assign_profile(folder, data["perfil"], source)
    else:
        raise ValueError("Indique un único fichero para sustituir.")
    return detail(folder)


TABLE_FIELDS = {
    "ancho_tablero_mm": ("size_mm", 1),
    "espesor_carbono_mm": ("tabletop", "thickness_mm"),
    "densidad_tablero_g_cm3": ("tabletop", "density_g_cm3"),
    "espesor_colchoneta_mm": ("mattress", "thickness_mm"),
    "densidad_colchoneta_g_cm3": ("mattress", "density_g_cm3"),
    "modelo": ("transmission", "model"),
}


def profile_candidates(folder):
    path, _ = assigned_profile(folder)
    if path is not None:
        return [(path, read_object(path))]
    candidates = []
    for path in sorted(folder.glob("*.json")):
        if path.name.startswith((".", "_")) or path.name in {"datos_informe.json", "registro_tc.json"}:
            continue
        path = case_file(folder, path.name)
        try:
            value = read_object(path)
        except (OSError, ValueError):
            continue
        if is_simple_profile(value) or {"version", "manufacturer", "model", "geometry", "factors"} <= value.keys():
            candidates.append((path, value))
    return candidates


def declared(value):
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def case_equipment(folder):
    selected = profile_candidates(folder)
    if len(selected) != 1:
        return None, None
    path, profile_data = selected[0]
    if not is_simple_profile(profile_data):
        return None, {"efectivo": profile_data.get("surface_factors", {}).get("provider"),
                      "cf_interno": profile_data.get("factors", {}).get("cf")}
    table = profile_data.get("table", {})
    mesa = {}
    for key, (section, attr) in TABLE_FIELDS.items():
        if section == "size_mm":
            size = declared(table.get(section))
            value = size[attr] if isinstance(size, list) and len(size) == 3 else None
        else:
            value = (table.get(section) or {}).get(attr)
        mesa[key] = declared(value)
    mesa["modelo"] = mesa["modelo"] or "chr"
    if mesa["espesor_colchoneta_mm"] and mesa["densidad_colchoneta_g_cm3"] is None:
        from dermadose.entrada.profile import MATTRESS_DENSITY
        mesa["densidad_colchoneta_g_cm3"] = MATTRESS_DENSITY
    mesa["t0"] = declared((table.get("transmission") or {}).get("t0"))
    cf = profile_data.get("calibration", {}).get("cf")
    factors = {"cf": declared(cf), "cf_fuente": cf.get("source") if isinstance(cf, dict) else None,
               "efectivo": None}
    try:
        # Resolves automatic selection and spectral fallback using the case's own profile.
        stat = path.stat()
        factors["efectivo"] = effective_factors(path, stat.st_mtime_ns, stat.st_size)
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return mesa, factors


@lru_cache(maxsize=256)
def effective_factors(path, modified, size):
    internal = to_internal(read_object(path), path.parent)
    return internal["_profile"]["beam_characterization"]["surface_factors"]


def save_table(folder, changes):
    import math
    from copy import deepcopy

    if not isinstance(changes, dict) or set(changes) - TABLE_FIELDS.keys():
        raise ValueError("Hay parámetros de mesa desconocidos.")
    selected = profile_candidates(folder)
    if len(selected) != 1 or not is_simple_profile(selected[0][1]):
        raise ValueError("Para editar la mesa, elija un único perfil de equipo en formato actual.")
    path, profile_data = selected[0]
    table = profile_data["table"]
    original, _ = case_equipment(folder)
    for key, value in changes.items():
        if key == "modelo":
            if value not in {"chr", "delorenzo"}:
                raise ValueError("Seleccione un modelo de transmisión válido.")
        elif value not in ("", None):
            if isinstance(value, bool):
                raise ValueError(f"Revise {key}.")
            value = float(value)
            if not math.isfinite(value) or value < 0 or (key != "espesor_colchoneta_mm" and value == 0):
                raise ValueError(f"Revise {key}.")
        else:
            continue
        if original[key] == value:
            continue
        section, attr = TABLE_FIELDS[key]
        if section == "size_mm":
            current = table[section]
            size = deepcopy(declared(current))
            size[attr] = value
            table[section] = size
        else:
            table.setdefault(section, {})[attr] = value
    to_internal(profile_data, path.parent)
    if profile_data != read_object(path):
        write_object(path, profile_data)
    return detail(folder)
