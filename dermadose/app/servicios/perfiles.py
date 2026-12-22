"""Biblioteca de perfiles, validación sin SpekPy y escrituras con historial."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
from importlib.util import find_spec
import json
import math
from pathlib import Path
import re
from threading import RLock, BoundedSemaphore
from uuid import uuid4

import numpy as np

from dermadose.domain import InputError
from dermadose.entrada.profile import to_internal, is_simple_profile, PACKAGE_DATA
from .casos import BUILTIN_PROFILES, atomic_bytes, resolve_case
from .esquema_perfil import FIELDS

LOCK = RLock()
POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="validar-perfil")
SLOTS = BoundedSemaphore(2)
VALIDATION_TIMEOUT = 20


class ProfileConflict(ValueError):
    pass


class ProfileInvalid(ValueError):
    def __init__(self, report):
        self.report = report
        super().__init__(report["errores"][0]["mensaje"])


def library(root, create=False):
    root = Path(root).resolve()
    path = root / "_perfiles"
    if path.resolve() != path or path.is_symlink():
        raise PermissionError("La biblioteca de perfiles debe pertenecer a la carpeta de casos.")
    if create:
        path.mkdir(exist_ok=True)
    return path


def filename(value):
    if not isinstance(value, str):
        raise ValueError("Indique un nombre para el perfil.")
    value = value.strip()
    if value.lower().endswith(".json"):
        value = value[:-5] + ".json"
    else:
        value += ".json"
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if (len(value) > 120 or len(value) <= 5 or value.startswith((".", "_")) or
            re.search(r'[\\/:*?"<>|\x00-\x1f]', value) or value.rstrip(". ") != value or
            value.split(".")[0].upper() in reserved):
        raise ValueError("Indique un nombre de perfil válido, sin rutas ni caracteres reservados.")
    return value


def path_for(root, identifier, writable=False):
    if not isinstance(identifier, str):
        raise PermissionError("Identificador de perfil no permitido.")
    if identifier.startswith("caso/"):
        parts = identifier.split("/")
        if len(parts) != 3 or writable:
            raise PermissionError("Los perfiles de los casos son de solo lectura. Duplica uno en la biblioteca.")
        folder = resolve_case(root, parts[1])
        path = folder / parts[2]
        if not parts[2] or "/" in parts[2] or "\\" in parts[2] or path.suffix.lower() != ".json" or path.resolve().parent != folder or path.is_symlink():
            raise PermissionError("El perfil debe pertenecer al caso.")
        if not path.is_file():
            raise FileNotFoundError("No se encuentra el perfil del caso.")
        candidate = decode(path.read_bytes())
        simple = is_simple_profile(candidate) and ({"device", "geometry", "table"} <= candidate.keys()
                 or path.name.casefold().startswith(("equipo", "perfil")))
        if not simple and not {"version", "manufacturer", "model", "geometry", "factors"} <= candidate.keys():
            raise PermissionError("El archivo solicitado no es un perfil de equipo del caso.")
        return path
    if identifier.count("/") != 1:
        raise PermissionError("Identificador de perfil no permitido.")
    location, name = identifier.split("/")
    try:
        valid_name = filename(name) == name
    except ValueError:
        valid_name = False
    if location not in {"distribuido", "biblioteca"} or not valid_name:
        raise PermissionError("Identificador de perfil no permitido.")
    if writable and location != "biblioteca":
        raise PermissionError("Los perfiles distribuidos son de solo lectura. Duplica el perfil en la biblioteca.")
    parent = BUILTIN_PROFILES.resolve() if location == "distribuido" else library(root)
    path = parent / name
    if path.resolve() != path or path.is_symlink():
        raise PermissionError("El perfil debe pertenecer a su biblioteca.")
    if not path.is_file():
        raise FileNotFoundError("No se encuentra el perfil solicitado.")
    if location == "distribuido":
        override = library(root) / "_perfiles_distribuidos" / name
        if override.resolve() != override or override.is_symlink():
            raise PermissionError("La versión local del perfil debe pertenecer a la biblioteca.")
        if override.is_file():
            return override
    return path


def version(path):
    return f"{path.stat().st_mtime_ns}:{sha256(path.read_bytes()).hexdigest()}"


def decode(raw):
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("El archivo no contiene un perfil JSON válido en UTF-8.") from exc
    if not isinstance(value, dict):
        raise ValueError("El perfil debe contener un objeto JSON.")
    return value


def value_at(data, path):
    value = data
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value.get("value") if isinstance(value, dict) and "value" in value else value


def field_for(message):
    paths = sorted((field["path"] for field in FIELDS), key=len, reverse=True)
    return next((path for path in paths if path in message), None) or next(
        (path for path in paths if path.split(".")[-1] in message), None)


def _validate(data, base):
    errors, warnings = [], []
    report = {"errores": errors, "avisos": warnings, "supuestos": [], "chr": [], "factores_por_defecto": {}}
    if not is_simple_profile(data):
        errors.append({"campo": None, "mensaje": "El editor admite perfiles en formato actual, por bloques."})
        return report
    def error(path, text):
        errors.append({"campo": path, "mensaje": text})
    for block in ("device", "geometry", "beam", "calibration", "table", "patient", "dosimetry", "default_factors"):
        if block in data and not isinstance(data[block], dict):
            error(block, "El bloque «" + block + "» debe contener campos de perfil.")
    if errors:
        return report
    try:
        json.dumps(data, allow_nan=False)
    except (ValueError, TypeError):
        error(None, "El perfil contiene números no finitos o valores no compatibles con JSON.")
        return report
    for field in FIELDS:
        path = field["path"]
        val = value_at(data, path)
        if val is None:
            if not field["optional"]:
                error(path, "Falta el dato «" + field["label"] + "».")
            continue  # Los requisitos condicionales los determina to_internal.
        kind = field["type"]
        raw = data
        for key in path.split("."):
            raw = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(raw, dict) and "source" in raw and not isinstance(raw["source"], str):
            error(path, "El origen del dato debe ser texto.")
        if kind == "calibration" and not isinstance(val, list) and type(val) not in (int, float):
            error(path, "El factor de calibración debe ser un número o una tabla por tensión.")
        if kind == "boolean" and not isinstance(val, bool):
            error(path, "«" + field["label"] + "» debe ser sí o no.")
        if kind in {"number", "default"} and (isinstance(val, bool) or not isinstance(val, (float, int))):
            error(path, "Introduzca un número en «" + field["label"] + "».")
        if kind == "text" and not isinstance(val, str):
            error(path, "Introduzca texto en «" + field["label"] + "».")
        elif kind == "text" and not field["optional"] and not val.strip():
            error(path, "Complete el texto de «" + field["label"] + "».")
        if kind == "select" and (not isinstance(val, str) or val not in field["choices"]):
            error(path, "Seleccione una opción válida en «" + field["label"] + "».")
        if kind in {"vector", "matrix"}:
            try:
                array = np.asarray(val, dtype=float)
                if array.shape != ((3,) if kind == "vector" else (3, 3)) or not np.isfinite(array).all():
                    raise ValueError()
                flat = val if kind == "vector" else [number for row in val for number in row]
                if any(type(number) not in (int, float) for number in flat):
                    raise ValueError()
                if kind == "matrix" and not np.allclose(array.T @ array, np.eye(3), atol=1e-6):
                    warnings.append("La matriz table.readings_to_motion no es ortonormal. Revisa las ganancias medidas.")
            except (ValueError, TypeError):
                error(path, "Revise las dimensiones y los números de «" + field["label"] + "».")
        if kind == "rows" or kind == "calibration" and isinstance(val, list):
            columns = field["columns"]
            if not isinstance(val, list) or any(not isinstance(row, dict) for row in val):
                error(path, "La tabla debe contener filas numéricas.")
            else:
                for row in val:
                    if any(type(row.get(key)) not in (int, float) or not math.isfinite(row[key]) or
                           (row[key] < 0 if key == "cu_mm" else row[key] <= 0) for key in columns):
                        error(path, "Revise las cifras de la tabla; kV, CF y CHR deben ser positivos y el Cu no negativo.")
                        break
                if kind == "calibration" and (len(val) < 2 or any(type(row.get("kvp")) not in (int, float) for row in val)
                                               or len({row.get("kvp") for row in val}) != len(val)):
                    error(path, "El factor por tensión necesita al menos dos tensiones distintas.")
        if kind == "reference":
            try:
                vectors = [np.asarray(value_at({"r": val}, "r." + key), dtype=float)
                           for key in ("isocenter_on_table_mm", "readings_mm")]
                if any(v.shape != (3,) or not np.isfinite(v).all() for v in vectors):
                    raise ValueError()
            except (ValueError, TypeError):
                error(path, "La referencia medida necesita tres coordenadas y tres lecturas de mesa.")
        if kind == "kernel":
            if not isinstance(val, (dict, bool)):
                error(path, "El núcleo debe ser una casilla o un bloque de opciones.")
            elif isinstance(val, dict):
                if type(val.get("enabled", False)) is not bool:
                    error(path, "Activado debe ser una casilla de sí o no.")
                for key, lower, upper in (("margin_mm", 0, 300), ("grid_mm", .5, 20), ("length_cm", .2, 30)):
                    if val.get(key) is not None and (type(val[key]) not in (int, float) or not lower <= val[key] <= upper):
                        error(path, f"{key}: indique un valor entre {lower:g} y {upper:g}.")
                if val.get("shape", "exponential_over_r") != "exponential_over_r":
                    error(path, "La forma del núcleo debe ser exponential_over_r.")
    t0 = value_at(data, "table.transmission.t0")
    if isinstance(t0, (int, float)) and not 0 < t0 <= 1:
        error("table.transmission.t0", "La transmisión T₀ debe ser mayor que cero y no superar uno.")
    if errors:
        return report
    dataset = value_at(data, "beam.spectral_dataset")
    if dataset:
        path = (Path(base) / dataset).resolve()
        if not any(path.is_relative_to(parent.resolve()) for parent in (Path(base), PACKAGE_DATA)):
            error("beam.spectral_dataset", "Las tablas deben estar en la biblioteca del perfil o en los datos distribuidos de DermaDose.")
        elif not (path / "metadata.json").is_file():
            error("beam.spectral_dataset", "No se encuentra metadata.json de las tablas espectrales declaradas.")
    if errors:
        return report
    candidate = deepcopy(data)
    # La validación no caracteriza tubos ni crea tablas o cachés espectrales.
    requested = value_at(candidate, "dosimetry.surface_factors")
    candidate.setdefault("dosimetry", {})["surface_factors"] = "benmakhlouf_2011"
    if requested != "benmakhlouf_2011":
        warnings.append("Validación provisional con Benmakhlouf; la comprobación espectral se hará al calcular o caracterizar.")
    try:
        internal = to_internal(candidate, Path(base))
        profile = internal["_profile"]
        report["avisos"] += profile.get("warnings", []) + internal.get("configuration_warnings", [])
        report["supuestos"] = profile.get("assumed_fields", [])
        report["chr"] = profile.get("hvl_check", [])
        report["factores_por_defecto"] = profile.get("default_factors", {}).get("usage", {})
    except (InputError, ValueError, TypeError, KeyError, OverflowError) as exc:
        text = str(exc)
        error("extends" if "extends" in text else field_for(text), text)
    return report


def validate(data, base):
    if not isinstance(data, dict):
        raise ValueError("El perfil debe ser un objeto JSON.")
    if not SLOTS.acquire(blocking=False):
        raise ProfileConflict("Hay otra validación en curso. Espera un momento y vuelve a intentarlo.")
    future = POOL.submit(_validate, deepcopy(data), Path(base))
    future.add_done_callback(lambda _: SLOTS.release())
    try:
        return future.result(timeout=VALIDATION_TIMEOUT)
    except TimeoutError:
        return {"errores": [{"campo": None, "mensaje": "La validación ha superado 20 segundos. Revisa el perfil y vuelve a intentarlo."}],
                "avisos": [], "supuestos": [], "chr": []}


@lru_cache(maxsize=128)
def cached_validation(raw, base):
    return validate(decode(raw), base)


def read(root, identifier):
    path = path_for(root, identifier)
    before = path.stat()
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        raise ProfileConflict("El perfil ha cambiado mientras se leía. Vuelve a abrirlo.")
    token = f"{after.st_mtime_ns}:{sha256(raw).hexdigest()}"
    return {"id": identifier, "datos": decode(raw), "modificado": token,
            "solo_lectura": not identifier.startswith("biblioteca/"),
            "spekpy": find_spec("spekpy") is not None,
            "validacion": cached_validation(raw, str(path.parent))}


def hide(root, identifier, modified):
    with LOCK:
        path = path_for(root, identifier)
        if identifier.startswith("biblioteca/") or version(path) != modified:
            raise ProfileConflict("Recarga el perfil antes de retirarlo de la lista.")
        storage = library(root, True) / "_ocultos.json"
        if storage.is_symlink():
            raise PermissionError("El historial de perfiles ocultos no admite enlaces.")
        items = read_hidden(root)
        items.add(identifier)
        atomic_bytes(storage, json.dumps(sorted(items)).encode("utf-8"))


def read_hidden(root):
    storage = library(root) / "_ocultos.json"
    if storage.is_symlink():
        raise PermissionError("El historial de perfiles ocultos no admite enlaces.")
    return set(json.loads(storage.read_text(encoding="utf-8"))) if storage.is_file() else set()


def restore_hidden(root):
    with LOCK:
        if read_hidden(root):
            atomic_bytes(library(root) / "_ocultos.json", b"[]")


def list_profiles(root):
    hidden = read_hidden(root)
    result = []
    sources = [("distribuido", BUILTIN_PROFILES.resolve()), ("biblioteca", library(root))]
    for location, parent in sources:
        for path in sorted(parent.glob("*.json")):
            identifier = location + "/" + path.name
            if identifier in hidden or path.name == "_ocultos.json":
                continue
            try:
                item = read(root, identifier)
                data, report = item["datos"], item["validacion"]
                device = data.get("device") if isinstance(data.get("device"), dict) else {}
                state = "con errores" if report["errores"] else "con avisos" if report["avisos"] else "válido"
                result.append({"id": identifier, "archivo": path.name, "nombre": device.get("name", path.stem),
                               "fabricante": device.get("manufacturer", ""), "modelo": device.get("model", ""),
                               "ubicacion": location,
                               "modificado": datetime.fromtimestamp(int(item["modificado"].split(":", 1)[0]) / 1e9).astimezone().isoformat(),
                               "estado": state, "supuestos": len(report["supuestos"])})
            except (ValueError, OSError):
                result.append({"id": identifier, "archivo": path.name, "nombre": path.stem, "fabricante": "", "modelo": "",
                               "ubicacion": location, "modificado": "", "estado": "con errores", "supuestos": None})
    return result


def compare(root, a, b):
    def flatten(data, path="", origin=""):
        if isinstance(data, dict) and "value" in data:
            return {path: {"valor": data["value"], "origen": data.get("source", ""), "presente": True}}
        if isinstance(data, dict):
            result = {}
            for key, value in data.items():
                if not key.startswith("_") and key != "source":
                    result.update(flatten(value, path + "." + key if path else key, data.get("source", origin)))
            return result
        return {path: {"valor": data, "origen": origin, "presente": True}}
    left, right = flatten(read(root, a)["datos"]), flatten(read(root, b)["datos"])
    return [{"campo": key, "a": left.get(key, {"presente": False}), "b": right.get(key, {"presente": False})}
            for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)]


def characterization_request(root, identifier, data):
    from importlib.util import find_spec
    if find_spec("spekpy") is None:
        raise ValueError("Instala SpekPy en el entorno de DermaDose: pip install spekpy==2.5.4")
    item = read(root, identifier)
    if item["validacion"]["errores"]:
        raise ProfileInvalid(item["validacion"])
    if value_at(item["datos"], "beam.anode_angle_deg") is None or len(item["datos"].get("beam", {}).get("hvl_measured", [])) < 3:
        raise ValueError("Se necesitan el ángulo del ánodo y al menos tres CHR medidas.")
    target = library(root, True) / filename(data.get("nombre_salida"))
    if target.exists() or target.is_symlink():
        raise ProfileConflict("El perfil de salida ya existe; elige otro nombre.")
    return path_for(root, identifier), target


def auxiliary(root, name):
    path = library(root, True) / name
    if path.resolve() != path or path.is_symlink():
        raise PermissionError("La carpeta auxiliar debe pertenecer a la biblioteca.")
    path.mkdir(exist_ok=True)
    return path


def stamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + uuid4().hex[:8]


def create(root, data):
    name = filename(data.get("nombre"))
    with LOCK:
        path = library(root, True) / name
        if path.exists() or path.is_symlink():
            raise ProfileConflict("Ya existe un perfil con ese nombre.")
        if "datos" in data:
            if not isinstance(data["datos"], dict):
                raise ValueError("El perfil importado debe ser un objeto JSON.")
            raw = (json.dumps(data["datos"], ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        else:
            source = path_for(root, data.get("desde", "distribuido/plantilla_equipo.json"))
            raw = source.read_bytes()
        if "extends" in decode(raw):
            raise ProfileInvalid({"errores": [{"campo": "extends", "mensaje": "El perfil contiene extends. Quita la herencia y completa los campos antes de importarlo."}],
                                  "avisos": [], "supuestos": [], "chr": []})
        if "datos" not in data and source.parent != path.parent:
            from .casos import independent_profile
            raw = independent_profile(source, path.parent)
        atomic_bytes(path, raw)
    return {"id": "biblioteca/" + name}


def save_distributed_copy(root, identifier, data, modified, name):
    from .casos import independent_profile

    if not identifier.startswith("distribuido/"):
        raise PermissionError("Esta opción solo se aplica a los perfiles distribuidos.")
    name = filename(name)
    with LOCK:
        source = path_for(root, identifier)
        if version(source) != modified:
            raise ProfileConflict("El perfil ha cambiado. Recárgalo antes de guardar.")
        path = library(root, True) / name
        if path.exists() or path.is_symlink():
            raise ProfileConflict("Ya existe un perfil con ese nombre. Elige otro o edita el de la biblioteca.")
        report = validate(data, source.parent)
        if report["errores"]:
            raise ProfileInvalid(report)
        atomic_bytes(path, independent_profile(source, path.parent, deepcopy(data)))
    return {"id": "biblioteca/" + name}


def save(root, identifier, data, modified):
    with LOCK:
        distributed = isinstance(identifier, str) and identifier.startswith("distribuido/")
        path = path_for(root, identifier, not distributed)
        if version(path) != modified:
            raise ProfileConflict("El perfil ha cambiado en disco. Recárgalo antes de guardar para revisar esos cambios.")
        report = validate(data, path.parent)
        if report["errores"]:
            raise ProfileInvalid(report)
        if version(path) != modified:
            raise ProfileConflict("El perfil ha cambiado durante la validación. Recárgalo antes de guardar.")
        raw = path.read_bytes()
        if data == decode(raw):
            return read(root, identifier)  # No reformatear un perfil abierto y guardado sin cambios.
        if distributed and path.parent == BUILTIN_PROFILES.resolve():
            from .casos import independent_profile
            destination = auxiliary(root, "_perfiles_distribuidos")
            atomic_bytes(destination / path.name, independent_profile(path, destination, deepcopy(data)))
            return read(root, identifier)
        history = auxiliary(root, "_historial_distribuidos" if distributed else "_historial")
        atomic_bytes(history / (path.name + "__" + stamp() + ".json"), raw)
        atomic_bytes(path, (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))
        pattern = re.compile(re.escape(path.name) + r"__\d{8}_\d{6}_\d{6}_[0-9a-f]{8}\.json$")
        backups = sorted((p for p in history.iterdir() if pattern.fullmatch(p.name)), key=lambda p: p.name, reverse=True)
        for old in backups[20:]:
            if old.resolve() != old or old.is_symlink():
                raise PermissionError("El historial no puede contener enlaces externos.")
            old.rename(auxiliary(root, "_papelera") / old.name)
    return read(root, identifier)


def rename(root, identifier, name, modified):
    with LOCK:
        old = path_for(root, identifier, True)
        if version(old) != modified:
            raise ProfileConflict("El perfil ha cambiado en disco. Recárgalo antes de renombrarlo.")
        target = library(root) / filename(name)
        if target != old:
            if target.exists() or target.is_symlink():
                raise ProfileConflict("Ya existe un perfil con ese nombre.")
            old.rename(target)
        return {"id": "biblioteca/" + target.name}


def trash(root, identifier, modified):
    with LOCK:
        path = path_for(root, identifier, True)
        if version(path) != modified:
            raise ProfileConflict("El perfil ha cambiado en disco. Recárgalo antes de retirarlo.")
        path.rename(auxiliary(root, "_papelera") / (path.name + "__" + stamp() + ".json"))
