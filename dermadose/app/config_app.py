"""Preferencias locales y selección explícita de la carpeta de casos."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


def config_path():
    if os.name == "nt":
        return Path(os.environ["APPDATA"]) / "DermaDose" / "app.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dermadose" / "app.json"


class Preferences:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else config_path()
        self.lock = Lock()

    def read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        if not isinstance(data, dict):
            raise ValueError("El archivo de preferencias debe contener un objeto JSON.")
        data = {"carpeta_casos": None, "paralelo": 1, **data}
        data.setdefault("carpetas_recientes", [data["carpeta_casos"]] if data["carpeta_casos"] else [])
        return data

    def update(self, changes):
        if not isinstance(changes, dict) or set(changes) - {"carpeta_casos", "paralelo", "columnas"}:
            raise ValueError("Preferencias no reconocidas.")
        if "paralelo" in changes and (type(changes["paralelo"]) is not int or changes["paralelo"] < 1):
            raise ValueError("El número de trabajos en paralelo debe ser un entero positivo.")
        if "carpeta_casos" in changes:
            changes = dict(changes, carpeta_casos=str(select_folder(changes["carpeta_casos"])))
        with self.lock:
            data = {**self.read(), **changes}
            if "carpeta_casos" in changes:
                selected = changes["carpeta_casos"]
                recent = [path for path in data["carpetas_recientes"]
                          if os.path.normcase(path) != os.path.normcase(selected)]
                data["carpetas_recientes"] = [selected, *recent][:5]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    json.dump(data, stream, ensure_ascii=False, indent=2)
                temporary.replace(self.path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return data


def absolute_folder(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Indique una ruta absoluta a una carpeta.")
    path = Path(value).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Indique una ruta absoluta sin segmentos '..'.")
    if os.name == "nt" and path.drive.startswith("\\\\"):
        raise ValueError("Seleccione una carpeta de una unidad local.")
    resolved = path.resolve(strict=True)
    if os.name == "nt" and resolved.drive.startswith("\\\\"):
        raise ValueError("Seleccione una carpeta de una unidad local.")
    if not resolved.is_dir():
        raise ValueError(f"La ruta no es una carpeta: {resolved}")
    return resolved


def select_folder(value):
    path = absolute_folder(value)
    try:
        # Windows ACLs may allow access checks while denying an actual write.
        with NamedTemporaryFile(prefix=".dermadose-", dir=path):
            pass
    except PermissionError as exc:
        raise PermissionError(f"No se puede escribir en la carpeta {path}.") from exc
    return path


def _directory_entries(path):
    children = []
    with os.scandir(path) as entries:
        for entry in entries:
            try:
                if entry.is_dir():
                    children.append({"nombre": entry.name, "ruta": entry.path})
            except OSError:
                # A protected folder or unavailable junction must not hide its siblings.
                continue
    return sorted(children, key=lambda child: child["nombre"].casefold())


def browse(value):
    if not value:
        if os.name == "nt":
            from ctypes import windll

            mask = windll.kernel32.GetLogicalDrives()
            roots = [f"{letter}:\\" for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ") if mask & (1 << index)]
        else:
            roots = ["/"]
        shortcuts = [{"nombre": "Carpeta personal", "ruta": str(Path.home())}]
        shortcuts.extend({"nombre": root, "ruta": root} for root in roots)
        return {"ruta": None, "padre": None, "carpetas": shortcuts}
    path = absolute_folder(value)
    return {"ruta": str(path), "padre": str(path.parent) if path.parent != path else None,
            "carpetas": _directory_entries(path)}
