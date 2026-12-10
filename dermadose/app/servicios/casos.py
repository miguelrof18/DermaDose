"""Descubrimiento de casos y comprobación de sus entradas."""

from functools import lru_cache
import json
from pathlib import Path

from pydicom import dcmread
from pydicom.uid import XRayRadiationDoseSRStorage

from dermadose.entrada.profile import is_simple_profile, to_internal
from dermadose.salida.archivos import AUDITORIA


def resolve_case(root, case_id):
    root = Path(root).resolve()
    if not case_id or case_id.startswith((".", "_")) or "/" in case_id or "\\" in case_id or case_id in {"resultados", "acumulados"}:
        raise PermissionError("Identificador de caso no permitido.")
    folder = root / case_id
    if folder.resolve().parent != root or folder.is_symlink():
        raise PermissionError("El caso debe estar dentro de la carpeta de casos.")
    if not folder.is_dir():
        raise FileNotFoundError(f"No existe el caso {case_id}.")
    return folder


@lru_cache(maxsize=2048)
def header(path, modified, size):
    tags = ["SOPClassUID", "StudyDate", "ContentDate", "StudyDescription", "ProtocolName"]
    data = dcmread(path, stop_before_pixels=True, specific_tags=tags)
    if data.get("SOPClassUID") != XRayRadiationDoseSRStorage:
        raise ValueError(f"{path.name} no es un informe estructurado de dosis de rayos X.")
    return (str(data.get("StudyDate") or data.get("ContentDate") or ""),
            str(data.get("StudyDescription") or data.get("ProtocolName") or ""))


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


def inspect_case(folder):
    row = {"id": folder.name, "estado": "incompleto", "motivo": "", "fecha": "", "procedimiento": ""}
    try:
        entries = [p for p in folder.iterdir() if p.is_file()]
        reports = [p for p in entries if p.suffix.lower() == ".dcm"]
        if len(reports) != 1:
            raise ValueError("Se necesita un único fichero RDSR .dcm.")
        if any(path.resolve().parent != folder for path in entries):
            raise PermissionError("Los ficheros de entrada deben estar dentro del caso.")
        row["fecha"], row["procedimiento"] = cached(header, reports[0])
        profiles = []
        for path in entries:
            if path.suffix.lower() == ".json" and path.resolve().parent == folder and cached(profile, path):
                profiles.append(path)
        if len(profiles) != 1:
            raise ValueError("Se necesita un único perfil de equipo.")
        row["estado"] = ("calculado" if any((folder / "resultados" / name).is_file()
                         for name in (f"{AUDITORIA}/resultados.json.gz", "resultados.json.gz", "resultados.json")) else "listo")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        row["motivo"] = str(exc)
    return row


def list_cases(root):
    root = Path(root).resolve()
    rows = []
    for path in root.iterdir():
        if path.name.startswith((".", "_")) or path.name in {"resultados", "acumulados"}:
            continue
        if path.is_dir() and not path.is_symlink() and path.resolve().parent == root:
            rows.append(inspect_case(path))
    return sorted(rows, key=lambda row: (row["fecha"], row["id"].casefold()), reverse=True)
