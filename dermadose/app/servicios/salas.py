"""Registro de salas e importaciones con cola persistente en la carpeta de trabajo."""

from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime
from hashlib import sha256
import json
import logging
import re
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, RLock, Thread
from time import monotonic
from uuid import uuid4

from pydicom import dcmread
from pydicom.filereader import read_file_meta_info
from pydicom.errors import InvalidDicomError
from pydicom.uid import XRayRadiationDoseSRStorage

from dermadose.entrada.rdsr import concept, descendants
from ..config_app import absolute_folder
from ..trabajos import JobConflict
from . import busqueda
from . import casos


LOG = logging.getLogger(__name__)
MARKER = "_dermadose_sala.json"
RETRYABLE = {"error", "interrumpido", "cancelado"}
# Al abrir la aplicación se relanzan los cálculos interrumpidos por cerrarla (o por un apagado o
# reinicio), salvo los que ya se interrumpieron tantas veces: podría ser el propio cálculo el que
# cierra el programa, y entonces se dejan para «Reintentar».
MAX_INTERRUPCIONES = 3
# Procedimientos de sala que se calculan a la vez: la preferencia «paralelo» de la aplicación,
# acotada (cada cálculo ocupa del orden de 0,7 GB de memoria).
MAX_SIMULTANEOS = 8
RESUMED = "Relanzado al abrir DermaDose: se interrumpió al cerrarse el programa."
# Calculados con una copia del perfil que ya no es la de su configuración (el perfil se editó después).
OUTDATED = """FROM procedimientos p JOIN versiones v ON p.version=v.id
    WHERE p.sala=? AND p.estado='terminado' AND p.perfil_calculo IS NOT NULL AND p.perfil_calculo<>v.sha256"""
OUTDATED_COUNT = "SELECT count(*) " + OUTDATED


SCHEMA = """
CREATE TABLE IF NOT EXISTS salas (
    id TEXT PRIMARY KEY, nombre TEXT NOT NULL COLLATE NOCASE UNIQUE,
    archivada INTEGER NOT NULL DEFAULT 0, pausada INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS versiones (
    id TEXT PRIMARY KEY, sala TEXT NOT NULL REFERENCES salas(id),
    desde TEXT NOT NULL, perfil TEXT NOT NULL, serie TEXT NOT NULL,
    estacion TEXT NOT NULL, opciones TEXT NOT NULL, sha256 TEXT NOT NULL,
    UNIQUE(sala, desde)
);
CREATE TABLE IF NOT EXISTS procedimientos (
    id TEXT PRIMARY KEY, sala TEXT NOT NULL REFERENCES salas(id),
    version TEXT REFERENCES versiones(id), estado TEXT NOT NULL,
    mensaje TEXT NOT NULL, ruta TEXT NOT NULL, sha256 TEXT,
    uid TEXT, estudio TEXT, fecha TEXT, descripcion TEXT NOT NULL,
    n_eventos INTEGER NOT NULL, intento INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS procedimientos_sala ON procedimientos(sala, estado);
CREATE INDEX IF NOT EXISTS procedimientos_uid ON procedimientos(uid);
CREATE INDEX IF NOT EXISTS procedimientos_estudio ON procedimientos(estudio);
CREATE TABLE IF NOT EXISTS eventos (
    uid TEXT NOT NULL, procedimiento TEXT NOT NULL REFERENCES procedimientos(id),
    PRIMARY KEY(uid, procedimiento)
);
CREATE TABLE IF NOT EXISTS intentos (
    procedimiento TEXT NOT NULL REFERENCES procedimientos(id),
    numero INTEGER NOT NULL, trabajo TEXT, estado TEXT NOT NULL, mensaje TEXT,
    PRIMARY KEY(procedimiento, numero)
);
"""


_INVALIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


# Carpetas que se pueden elegir a la vez al importar (cada ruta ocupa unos 100-200 bytes en la petición).
MAX_IMPORT_FOLDERS = 20_000


def case_folder_name(export_root, rdsr_path):
    """Identificador del procedimiento = nombre de su carpeta en la exportación del PACS (o del archivo, si el
    RDSR está suelto en la raíz). Se limpia para que sea un nombre de carpeta válido en Windows."""
    rdsr_path, export_root = Path(rdsr_path), Path(export_root)
    name = rdsr_path.parent.name if rdsr_path.parent != export_root else rdsr_path.stem
    name = _INVALIDOS.sub("_", name).strip(" .")[:120]
    if not name or name.casefold() in _RESERVADOS or name.startswith(("_", ".")) or name.casefold() in casos.RESERVED:
        name = "proc_" + (name.lstrip("_.") or "sin_nombre")
    return name


def room_dir(root, room_name):
    """Carpeta de una sala: <carpeta de salas>/<nombre que le dio el usuario>."""
    name = _INVALIDOS.sub("_", str(room_name or "")).strip(" .")[:80] or "sala"
    if name.casefold() in _RESERVADOS or name.startswith(("_", ".")) or name.casefold() == "dermadose.sqlite":
        name = "sala_" + name.lstrip("_.")
    return Path(root) / name


def case_location(root, item, room_name):
    """Dónde está (o irá) la carpeta de un procedimiento: la existente si ya se materializó (también las
    antiguas sala-<id> en la raíz), si no salas/<sala>/<identificador>."""
    try:
        return casos.resolve_case(root, folder_of(item))
    except FileNotFoundError:
        return room_dir(root, room_name) / folder_of(item)


def folder_of(item):
    """Carpeta del caso de un procedimiento: su identificador, o sala-<id> si se importó antes de usarlo."""
    return item.get("carpeta") or ("sala-" + item["id"])


def hide(path):
    """Ocultar en Windows la carpeta interna del registro, para que en salas solo se vean las salas."""
    if os.name != "nt":
        return
    try:
        import ctypes
        attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attributes != -1 and not attributes & 2:
            ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes | 2)
    except (OSError, AttributeError):
        pass


def room_area(root):
    path = Path(root).resolve() / "_salas"
    if path.resolve() != path or path.is_symlink():
        raise PermissionError("La carpeta de salas debe estar dentro de la carpeta de trabajo.")
    return path


def file_hash(path):
    with path.open("rb") as stream:
        return sha256_stream(stream)


def sha256_stream(stream):
    digest = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def _not_a_dose_report(path):
    """Mirar solo la cabecera del archivo (unos cientos de bytes): las imágenes y vídeos de la exportación se
    descartan sin leerlos enteros, que es lo que hacía lenta la importación."""
    try:
        meta = read_file_meta_info(path)
    except (InvalidDicomError, OSError, ValueError, TypeError, EOFError, AttributeError, KeyError):
        return False  # sin cabecera estándar: se lee entero, como antes
    kind = meta.get("MediaStorageSOPClassUID")
    return kind is not None and kind != XRayRadiationDoseSRStorage


def read_report(path):
    """Leer la identidad y los eventos sin cargar imágenes ni exponer datos del paciente."""
    if _not_a_dose_report(path):
        return None
    data = dcmread(path, stop_before_pixels=True)
    if data.get("SOPClassUID") != XRayRadiationDoseSRStorage:
        return None
    nodes = list(descendants(data))
    codes = {}
    for item in nodes:
        key = concept(item)
        if key and key[0] == "DCM":
            codes.setdefault(key[1], []).append(item)
    serials = {str(item.get("TextValue", "")).strip() for item in codes.get("121016", [])}
    stations = {str(item.get("TextValue", "")).strip() for item in codes.get("121013", [])}
    serials.discard("")
    stations.discard("")
    if not serials and data.get("DeviceSerialNumber"):
        serials.add(str(data.DeviceSerialNumber).strip())
    if not stations and data.get("StationName"):
        stations.add(str(data.StationName).strip())

    timestamps = sorted(str(item.get("DateTime", ""))[:8] for item in codes.get("111526", [])
                        if len(str(item.get("DateTime", ""))) >= 8)
    raw_date = timestamps[0] if timestamps else str(data.get("StudyDate") or data.get("ContentDate") or "")
    try:
        if len(raw_date) != 8 or not raw_date.isdecimal():
            raise ValueError
        day = date(int(raw_date[:4]), int(raw_date[4:6]), int(raw_date[6:])).isoformat()
    except ValueError:
        day = None
    events = {str(item.get("UID", "")) for item in codes.get("113769", []) if item.get("UID")}
    return {
        "clave_busqueda": busqueda.clave_paciente(data.get("PatientID")),
        "uid": str(data.get("SOPInstanceUID") or "") or None,
        "estudio": str(data.get("StudyInstanceUID") or "") or None,
        "fecha": day, "descripcion": str(data.get("StudyDescription") or data.get("ProtocolName") or ""),
        "eventos": sorted(events), "n_eventos": len(codes.get("113706", [])),
        "series": serials, "estaciones": stations,
        "dispositivos": {str(item.UID) for item in codes.get("121012", []) if item.get("UID")},
    }


def identify(report, versions):
    if not report["uid"]:
        return None, "El informe no trae un identificador de documento DICOM."
    if not report["fecha"]:
        return None, "Falta una fecha válida para seleccionar la configuración de sala."
    # La configuración vigente en la fecha del procedimiento; si es anterior a todas, la más antigua.
    version = next((v for v in versions if v["desde"] <= report["fecha"]), versions[-1] if versions else None)
    if not version:
        return None, "La sala no tiene ninguna configuración."
    if not report["n_eventos"]:
        return version["id"], "El informe no contiene eventos de irradiación."
    if len(report["series"]) > 1 or len(report["estaciones"]) > 1 or len(report["dispositivos"]) > 1:
        return version["id"], "El informe identifica varios equipos o estaciones."
    for field, values in (("serie", report["series"]), ("estacion", report["estaciones"])):
        expected = version[field].casefold()
        if expected and values:
            if expected not in {value.casefold() for value in values}:
                return version["id"], "La identificación del equipo no coincide con la configuración de sala."
    return version["id"], ""


class Rooms:
    def __init__(self, server):
        self.server = server
        self.lock = RLock()
        self.roots = {}
        self.previews = {}
        self.wake = Event()
        self.stopping = Event()
        self.active = {}            # (carpeta, sala, procedimiento) -> trabajo en curso
        self.workers = []
        self._ensure_workers()

    def _limit(self):
        try:
            value = int(self.server.effective_preferences().get("paralelo") or 1)
        except Exception:
            value = 1
        return min(max(value, 1), MAX_SIMULTANEOS)

    def _ensure_workers(self):
        """Un hilo por procedimiento simultáneo; si se sube «paralelo», se añaden al vuelo."""
        while len(self.workers) < self._limit() and not self.stopping.is_set():
            thread = Thread(target=self._worker, args=(len(self.workers),),
                            name=f"dermadose-salas-{len(self.workers)}", daemon=True)
            self.workers.append(thread)
            thread.start()

    @contextmanager
    def connect(self, root):
        home = room_area(root)
        home.mkdir(exist_ok=True)
        db = home / "salas.sqlite"
        if db.resolve() != db or db.is_symlink():
            raise PermissionError("El registro de salas debe estar dentro de la carpeta de trabajo.")
        con = sqlite3.connect(db, timeout=15)
        try:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            # Las conexiones frecuentes de consulta no vuelven a ejecutar DDL.
            if not con.execute("PRAGMA user_version").fetchone()[0]:
                con.executescript(SCHEMA + "PRAGMA user_version=1;")
            if con.execute("PRAGMA user_version").fetchone()[0] < 2:
                # v2: identificador del procedimiento (nombre de su carpeta en la exportación).
                if "carpeta" not in {r[1] for r in con.execute("PRAGMA table_info(procedimientos)")}:
                    con.execute("ALTER TABLE procedimientos ADD COLUMN carpeta TEXT")
                con.execute("CREATE INDEX IF NOT EXISTS procedimientos_carpeta ON procedimientos(carpeta)")
                con.execute("PRAGMA user_version=2")
            if con.execute("PRAGMA user_version").fetchone()[0] < 3:
                # v3: los repetidos se buscan solo en la misma sala, así que un evento puede estar en varias salas.
                pk = [r[1] for r in con.execute("PRAGMA table_info(eventos)") if r[5]]
                if pk == ["uid"]:
                    con.executescript("""BEGIN;
                        CREATE TABLE eventos_v3 (uid TEXT NOT NULL, procedimiento TEXT NOT NULL REFERENCES procedimientos(id),
                                                 PRIMARY KEY(uid, procedimiento));
                        INSERT INTO eventos_v3 SELECT uid, procedimiento FROM eventos;
                        DROP TABLE eventos; ALTER TABLE eventos_v3 RENAME TO eventos; COMMIT;""")
                con.execute("PRAGMA user_version=3")
            if con.execute("PRAGMA user_version").fetchone()[0] < 4:
                # v4: huella del perfil con el que se calculó cada procedimiento, para avisar si el perfil cambia.
                if "perfil_calculo" not in {r[1] for r in con.execute("PRAGMA table_info(procedimientos)")}:
                    con.execute("ALTER TABLE procedimientos ADD COLUMN perfil_calculo TEXT")
                con.execute("""UPDATE procedimientos SET perfil_calculo=(SELECT sha256 FROM versiones v WHERE v.id=procedimientos.version)
                               WHERE perfil_calculo IS NULL AND estado IN ('terminado','calculando')""")
                con.execute("PRAGMA user_version=4")
            if con.execute("PRAGMA user_version").fetchone()[0] < 5:
                # v5: aviso en la sala cuando cambia su perfil, hasta que el usuario lo cierra.
                if "aviso_perfil" not in {r[1] for r in con.execute("PRAGMA table_info(salas)")}:
                    con.execute("ALTER TABLE salas ADD COLUMN aviso_perfil TEXT")
                con.execute("PRAGMA user_version=5")
            with con:
                yield con
        finally:
            con.close()

    def activate(self, root):
        root = Path(root).resolve()
        with self.lock:
            if root in self.roots:
                return
            home = room_area(root)
            home.mkdir(exist_ok=True)
            lease_path = home / "cola.lock"
            if lease_path.resolve() != lease_path or lease_path.is_symlink():
                raise PermissionError("El bloqueo de salas debe estar dentro de la carpeta de trabajo.")
            lease = lease_path.open("a+b")
            try:
                if os.name == "nt":
                    import msvcrt
                    lease.seek(0)
                    msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                lease.close()
                raise JobConflict("Otra instancia de DermaDose tiene abierta la cola de esta carpeta.") from exc
            try:
                with self.connect(root) as con:
                    con.execute("UPDATE intentos SET estado='interrumpido' WHERE estado='calculando'")
                    con.execute("""UPDATE procedimientos SET estado='interrumpido',
                                mensaje='El programa se cerró durante el cálculo. Puedes reintentarlo.'
                                WHERE estado='calculando'""")
                    con.execute("""UPDATE procedimientos SET estado='pendiente', mensaje=?
                                WHERE estado='interrumpido' AND (SELECT COUNT(*) FROM intentos i
                                      WHERE i.procedimiento=procedimientos.id AND i.estado='interrumpido') < ?""",
                                (RESUMED, MAX_INTERRUPCIONES))
            except Exception:
                lease.close()
                raise
            self.roots[root] = lease
            self._tidy(root)
            self.wake.set()

    def _recover_removals(self, root, con):
        """Reponer carpetas si la transacción no llegó a confirmarse."""
        home = room_area(root)
        for pending in home.glob(".retirada-*"):
            if not re.fullmatch(r"\.retirada-[0-9a-f]{32}", pending.name):
                continue
            if pending.is_symlink() or pending.resolve() != pending or not pending.is_dir():
                continue
            try:
                for source in pending.iterdir():
                    if not re.fullmatch(r"[0-9a-f]{32}(?:\.dcm)?", source.name):
                        continue
                    if source.is_symlink() or source.resolve() != source:
                        continue
                    row = con.execute("""SELECT p.id,p.carpeta,s.nombre FROM procedimientos p
                        JOIN salas s ON s.id=p.sala WHERE p.id=?""", (source.stem,)).fetchone()
                    if not row:
                        continue
                    if source.suffix == ".dcm":
                        target = self._incoming_path(root, row["id"])
                    else:
                        marker = casos.read_object(casos.case_file(source, MARKER))
                        if marker.get("procedimiento") != row["id"]:
                            continue
                        target = case_location(root, dict(row), row["nombre"])
                    if not target.exists() and target.resolve() == target:
                        target.parent.mkdir(exist_ok=True)
                        source.rename(target)
                if not any(pending.iterdir()):
                    pending.rmdir()
            except (OSError, ValueError):
                LOG.exception("No se pudo recuperar una retirada interrumpida.")

    def _tidy(self, root):
        """Dejar cada sala en su carpeta y cada procedimiento importado dentro, también los de versiones anteriores."""
        hide(room_area(root))
        try:
            with self.connect(root) as con:
                self._recover_removals(root, con)
                names = [r["nombre"] for r in con.execute("SELECT nombre FROM salas WHERE NOT archivada")]
                items = [dict(r) for r in con.execute("""SELECT p.*, v.opciones, v.sha256 AS perfil_sha256, s.nombre
                    FROM procedimientos p JOIN versiones v ON p.version=v.id JOIN salas s ON p.sala=s.id""")]
        except (OSError, sqlite3.Error):
            LOG.warning("No se pudo leer el registro de salas para ordenar sus carpetas.")
            return
        for name in names:
            try:
                room_dir(root, name).mkdir(parents=True, exist_ok=True)
            except OSError:
                LOG.warning("No se pudo crear la carpeta de la sala %s.", name)
        for item in items:
            try:
                if not self._incoming_path(root, item["id"]).exists():
                    continue
                self._materialize(root, item)
            except (OSError, ValueError, KeyError, TypeError, JobConflict):
                LOG.warning("No se pudo llevar el procedimiento %s a la carpeta de su sala.", item["id"])
        # Perfiles editados antes de que existiera la actualización al guardar, o mientras la aplicación estaba
        # cerrada: las salas reciben su versión actual al abrir (la página de la sala ofrece recalcular).
        self.refresh_profiles(root)

    def refresh_profiles(self, root, identifier=None):
        """refresh_profile para cada perfil de las salas (o de una sala). Devuelve las salas cambiadas."""
        try:
            with self.connect(root) as con:
                keys = [r[0] for r in con.execute("""SELECT DISTINCT v.perfil FROM versiones v JOIN salas s ON v.sala=s.id
                                                     WHERE NOT s.archivada AND (? IS NULL OR s.id=?)""", (identifier, identifier))]
        except (OSError, sqlite3.Error):
            LOG.warning("No se pudo leer el registro de salas para comprobar sus perfiles.")
            return []
        changed = []
        for key in keys:
            try:
                changed.extend(self.refresh_profile(root, key))
            except (OSError, ValueError, KeyError, TypeError, JobConflict) as exc:
                LOG.warning("No se pudo comprobar el perfil %s de las salas: %s", key, exc)
        return [c for c in changed if identifier is None or c["sala"] == identifier]

    @staticmethod
    def room(con, identifier):
        row = con.execute("SELECT * FROM salas WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise FileNotFoundError("Sala no encontrada.")
        return dict(row)

    @staticmethod
    def versions(con, identifier):
        return [dict(row) for row in con.execute(
            "SELECT * FROM versiones WHERE sala=? ORDER BY desde DESC", (identifier,))]

    @staticmethod
    def profile_name(root, version_id):
        if not version_id:
            return None
        snapshot = room_area(root) / version_id / "equipo.json"
        if snapshot.resolve() != snapshot:
            return None
        try:
            profile = casos.read_object(snapshot)
            return (profile.get("device") or {}).get("name") or profile.get("name")
        except (OSError, ValueError, AttributeError):
            return None

    def list(self, root):
        with self.lock, self.connect(root) as con:
            rows = con.execute("""SELECT s.*, v.perfil, v.id AS version_activa, COUNT(p.id) AS procedimientos,
                COUNT(CASE WHEN p.estado='terminado' THEN 1 END) AS calculados
                FROM salas s LEFT JOIN versiones v ON v.id=COALESCE((SELECT id FROM versiones
                    WHERE sala=s.id AND desde<=? ORDER BY desde DESC LIMIT 1),
                    (SELECT id FROM versiones WHERE sala=s.id ORDER BY desde LIMIT 1))
                LEFT JOIN procedimientos p ON p.sala=s.id GROUP BY s.id ORDER BY s.archivada, s.nombre""",
                (date.today().isoformat(),))
            return [{**dict(row), "perfil_nombre": self.profile_name(root, row["version_activa"])} for row in rows]

    def detail(self, root, identifier, page=1, state="", since="", until="", search=""):
        if since:
            since = date.fromisoformat(since).isoformat()
        if until:
            until = date.fromisoformat(until).isoformat()
        if since and until and since > until:
            raise ValueError("La fecha inicial debe ser anterior o igual a la final.")
        with self.lock, self.connect(root) as con:
            room = self.room(con, identifier)
            versions = self.versions(con, identifier)
            for version in versions:
                version["opciones"] = json.loads(version["opciones"])
                version["perfil_nombre"] = self.profile_name(root, version["id"])
            counts = {row[0]: row[1] for row in con.execute(
                "SELECT estado, count(*) FROM procedimientos WHERE sala=? GROUP BY estado", (identifier,))}
            room["desactualizados"] = con.execute(OUTDATED_COUNT, (identifier,)).fetchone()[0]
            where = """p.sala=? AND (?='' OR p.estado=?) AND (?='' OR p.fecha>=?) AND (?='' OR p.fecha<=?)"""
            params = [identifier, state, state, since, since, until, until]
            keys = busqueda.terms(search)
            if keys:
                busqueda.index_room_history(con, root, identifier, self._incoming_path)
                where += """ AND (instr(lower(p.descripcion),lower(?)) OR instr(lower(coalesce(p.carpeta,'sala-'||p.id)),lower(?))
                    OR EXISTS (SELECT 1 FROM claves_busqueda c WHERE c.procedimiento=p.id AND c.clave IN (?,?)))"""
                params.extend([search.strip(), search.strip(), *keys])
            filtered = con.execute("SELECT count(*) FROM procedimientos p WHERE " + where, params).fetchone()[0]
            rows = con.execute("""SELECT p.id, p.estado, p.mensaje, p.fecha, p.descripcion, p.intento,
                v.perfil, v.desde, p.ruta, p.carpeta FROM procedimientos p LEFT JOIN versiones v ON p.version=v.id
                WHERE """ + where + " ORDER BY p.fecha DESC, p.rowid DESC LIMIT 50 OFFSET ?",
                (*params, (page - 1) * 50))
            procedures = []
            for row in rows:
                item = dict(row)
                source = item.pop("ruta")
                item["carpeta"] = folder_of(item)
                if item["estado"] in {"revisar", "error", "interrumpido"}:
                    item["archivo"] = Path(source).name
                procedures.append(item)
            return {**room, "versiones": versions, "recuentos": counts, "procedimientos": procedures, "total_filtrado": filtered}

    def save(self, root, data, identifier=None):
        with self.lock, self.connect(root) as con:
            name = data.get("nombre")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
                raise ValueError("Indica un nombre de sala de hasta 120 caracteres.")
            name = name.strip()
            if con.execute("SELECT 1 FROM salas WHERE nombre=? AND id<>?", (name, identifier or "")).fetchone():
                raise JobConflict("Ya hay una sala con ese nombre.")
            config = data.get("configuracion")
            if identifier:
                if self.room(con, identifier)["archivada"]:
                    raise JobConflict("Reactiva la sala antes de editarla.")
                con.execute("UPDATE salas SET nombre=? WHERE id=?", (name, identifier))
            else:
                identifier = uuid4().hex
                con.execute("INSERT INTO salas(id,nombre) VALUES (?,?)", (identifier, name))
                if config is None:
                    raise ValueError("Selecciona el perfil y las opciones de la sala.")
            if config is not None:
                self._save_version(root, con, identifier, config)
            # Carpeta de la sala con el nombre que le da el usuario; ahí se guarda lo que se importe.
            # (Si se renombra, los procedimientos ya importados se quedan en la carpeta anterior.)
            room_dir(root, name).mkdir(parents=True, exist_ok=True)
            return {"id": identifier}

    def _save_version(self, root, con, identifier, config):
        if not isinstance(config, dict):
            raise ValueError("La configuración de sala debe ser un objeto.")
        since = date.fromisoformat(config.get("desde", "")).isoformat()
        if con.execute("SELECT 1 FROM versiones WHERE sala=? AND desde=?", (identifier, since)).fetchone():
            raise JobConflict("Ya hay una versión con esa fecha. Elige otra fecha de vigencia.")
        opts = config.get("opciones", {})
        casos.option_args(opts)
        key = config.get("perfil")
        source = self._profile_source(root, key)
        serial, station = (config.get(field, "") for field in ("serie", "estacion"))
        if any(not isinstance(v, str) or len(v) > 160 for v in (serial, station)):
            raise ValueError("Revisa los identificadores del equipo.")
        vid = uuid4().hex
        home = room_area(root)
        with TemporaryDirectory(prefix=".version-", dir=home) as pending:
            stage = Path(pending) / "perfil"
            stage.mkdir()
            raw = casos.independent_profile(source, stage)
            (stage / "equipo.json").write_bytes(raw)
            con.execute("INSERT INTO versiones VALUES (?,?,?,?,?,?,?,?)",
                        (vid, identifier, since, key, serial.strip(), station.strip(), json.dumps(opts), sha256(raw).hexdigest()))
            stage.rename(home / vid)

    def _profile_source(self, root, key):
        """Perfil de la biblioteca: el de la carpeta de casos abierta (donde se editan, también las versiones
        locales de los distribuidos) y, si no está ahí, el distribuido."""
        working = self.server.effective_preferences().get("carpeta_casos")
        if working:
            try:
                return casos.profile_source(key, working)
            except ValueError:
                pass
        return casos.profile_source(key, root)

    def refresh_profile(self, root, key):
        """Llevar a las salas que usan el perfil ``key`` su versión actual. Devuelve las salas cambiadas con
        cuántos procedimientos calculados quedan con el perfil anterior. No toca una configuración con un
        procedimiento calculándose: se actualizará al guardar de nuevo el perfil."""
        root = Path(root).resolve()
        changed = []
        with self.lock:
            with self.connect(root) as con:
                rows = [dict(r) for r in con.execute("""SELECT v.*, s.nombre FROM versiones v JOIN salas s ON v.sala=s.id
                                                        WHERE v.perfil=? AND NOT s.archivada""", (key,))]
            if not rows:
                return []
            source = self._profile_source(root, key)
            home = room_area(root)
            for row in rows:
                with TemporaryDirectory(prefix=".version-", dir=home) as pending:
                    stage = Path(pending) / "perfil"
                    stage.mkdir()
                    raw = casos.independent_profile(source, stage)
                    digest = sha256(raw).hexdigest()
                    if digest == row["sha256"]:
                        continue
                    with self.connect(root) as con:
                        busy = con.execute("SELECT 1 FROM procedimientos WHERE version=? AND estado='calculando' LIMIT 1",
                                           (row["id"],)).fetchone()
                    if busy:
                        changed.append({"sala": row["sala"], "nombre": row["nombre"], "ocupada": True})
                        continue
                    (stage / "equipo.json").write_bytes(raw)
                    current = home / row["id"]
                    if current.resolve() != current or current.is_symlink():
                        raise PermissionError("La copia del perfil de la sala no es segura.")
                    old = Path(pending) / "anterior"
                    current.rename(old)
                    try:
                        stage.rename(current)
                        with self.connect(root) as con:
                            con.execute("UPDATE versiones SET sha256=? WHERE id=?", (digest, row["id"]))
                            con.execute("UPDATE salas SET aviso_perfil=? WHERE id=?",
                                        (datetime.now().isoformat(timespec="minutes"), row["sala"]))
                    except BaseException:
                        if current.exists():
                            shutil.rmtree(current)
                        old.rename(current)
                        raise
                    changed.append({"sala": row["sala"], "nombre": row["nombre"]})
            with self.connect(root) as con:
                for item in changed:
                    item["desactualizados"] = con.execute(OUTDATED_COUNT, (item["sala"],)).fetchone()[0]
        self.wake.set()
        return changed

    def dismiss_profile_notice(self, root, identifier):
        """Cerrar el aviso de perfil cambiado de la sala."""
        with self.lock, self.connect(root) as con:
            self.room(con, identifier)
            con.execute("UPDATE salas SET aviso_perfil=NULL WHERE id=?", (identifier,))
        return {}

    def recalculate_outdated(self, root, identifier):
        """Volver a calcular los procedimientos calculados con una versión anterior del perfil."""
        with self.lock, self.connect(root) as con:
            if self.room(con, identifier)["archivada"]:
                raise JobConflict("Reactiva la sala antes de recalcular.")
            count = con.execute("UPDATE procedimientos SET estado='pendiente',mensaje='' WHERE id IN (SELECT p.id "
                                + OUTDATED + ")", (identifier,)).rowcount
        self.wake.set()
        return {"encolados": count}

    def set_state(self, root, identifier, action):
        with self.lock, self.connect(root) as con:
            room = self.room(con, identifier)
            live = con.execute("""SELECT 1 FROM procedimientos WHERE sala=?
                              AND estado IN ('pendiente','calculando') LIMIT 1""", (identifier,)).fetchone()
            if action == "eliminar":
                if live:
                    raise JobConflict("Pausa la sala y cancela sus procedimientos pendientes antes de archivarla.")
                has_cases = con.execute("SELECT 1 FROM procedimientos WHERE sala=?", (identifier,)).fetchone()
                if has_cases:
                    con.execute("UPDATE salas SET archivada=1 WHERE id=?", (identifier,))
                    return {"archivada": True}
                con.execute("DELETE FROM versiones WHERE sala=?", (identifier,))
                con.execute("DELETE FROM salas WHERE id=?", (identifier,))
                return {"archivada": False}
            if action == "reactivar":
                con.execute("UPDATE salas SET archivada=0 WHERE id=?", (identifier,))
            elif action in {"pausar", "reanudar"}:
                if room["archivada"]:
                    raise JobConflict("Reactiva la sala antes de usar la cola.")
                con.execute("UPDATE salas SET pausada=? WHERE id=?", (int(action == "pausar"), identifier))
            elif action == "cancelar-pendientes":
                con.execute("""UPDATE procedimientos SET estado='cancelado', mensaje='Cancelado antes de empezar.'
                               WHERE sala=? AND estado='pendiente'""", (identifier,))
            self.wake.set()
            return {}

    def delete_room(self, root, identifier, name):
        """Eliminar la sala por completo: sus procedimientos con sus resultados, sus configuraciones y su carpeta."""
        root = Path(root).resolve()
        with self.lock:
            with self.connect(root) as con:
                room = self.room(con, identifier)
                if not isinstance(name, str) or name.strip().casefold() != room["nombre"].casefold():
                    raise ValueError("Escribe el nombre exacto de la sala para confirmar que quieres eliminarla.")
                if con.execute("""SELECT 1 FROM procedimientos WHERE sala=?
                                  AND estado IN ('pendiente','calculando') LIMIT 1""", (identifier,)).fetchone():
                    raise JobConflict("Cancela los procedimientos pendientes y espera a que termine el cálculo en curso antes de eliminar la sala.")
                ids = [r[0] for r in con.execute("SELECT id FROM procedimientos WHERE sala=?", (identifier,))]
                versions = [r[0] for r in con.execute("SELECT id FROM versiones WHERE sala=?", (identifier,))]
            for start in range(0, len(ids), 500):
                self.remove_procedures(root, identifier, ids[start:start + 500])
            home = room_area(root)
            for version in versions:
                folder = home / version
                if len(version) != 32 or any(c not in "0123456789abcdef" for c in version):
                    continue
                if folder.is_dir() and not folder.is_symlink() and folder.resolve().parent == home:
                    shutil.rmtree(folder)
            with self.connect(root) as con:
                con.execute("DELETE FROM versiones WHERE sala=?", (identifier,))
                con.execute("DELETE FROM salas WHERE id=?", (identifier,))
            kept = False
            folder = room_dir(root, room["nombre"])
            if folder.is_dir() and not folder.is_symlink():
                try:
                    folder.rmdir()
                except OSError:
                    kept = True  # contiene archivos que no son de DermaDose: no se tocan
            self.wake.set()
            return {"eliminada": True, "carpeta_conservada": str(folder) if kept else None}

    @staticmethod
    def duplicate(con, report, room):
        """Repetidos dentro de la misma sala. El mismo procedimiento en otra sala no es un error."""
        if report["uid"]:
            existing = con.execute("""SELECT sha256 FROM procedimientos WHERE uid=? AND sala=?
                AND estado NOT IN ('revisar','resuelto') LIMIT 1""", (report["uid"], room)).fetchone()
            if existing:
                return ("duplicado", "Este procedimiento ya está importado en esta sala.") if existing[0] == report["sha256"] else (
                    "revisar", "Hay otro informe con el mismo UID y contenido distinto.")
        for event in report["eventos"]:
            if con.execute("""SELECT 1 FROM eventos e JOIN procedimientos p ON p.id=e.procedimiento
                              WHERE e.uid=? AND p.sala=?""", (event, room)).fetchone():
                return "revisar", "El informe comparte eventos con un procedimiento ya registrado."
        if report["estudio"] and con.execute("""SELECT 1 FROM procedimientos p WHERE estudio=? AND sala=?
                AND estado NOT IN ('revisar','resuelto') AND (?=0 OR p.n_eventos<>(SELECT count(*) FROM eventos WHERE procedimiento=p.id))
                LIMIT 1""", (report["estudio"], room, int(len(report["eventos"]) == report["n_eventos"]))).fetchone():
            return "revisar", "Hay otro informe del mismo estudio. Comprueba si es una revisión o un procedimiento distinto."
        return None, ""

    @staticmethod
    def _sources(data):
        """Carpetas que importar: una (``ruta``) o varias (``rutas``). Con varias, el identificador de un RDSR
        suelto en una de ellas es el nombre de esa carpeta (no el del archivo), como si se hubieran exportado
        juntas; las que están dentro de otra elegida se ignoran para no leerlas dos veces."""
        paths = data.get("rutas")
        if paths is None:
            return [(absolute_folder(data.get("ruta")), None)]
        if not isinstance(paths, list) or not paths or len(paths) > MAX_IMPORT_FOLDERS:
            raise ValueError(f"Indica entre 1 y {MAX_IMPORT_FOLDERS} carpetas; para más, elige la carpeta que las contiene.")
        folders = []
        for item in paths:
            folder = absolute_folder(item)
            if folder not in folders:
                folders.append(folder)
        chosen = set(folders)       # descartar las que están dentro de otra elegida (sin comparar todas con todas)
        folders = [f for f in folders if not any(parent in chosen for parent in f.parents)]
        if len(folders) == 1:
            return [(folders[0], None)]
        return [(folder, folder.parent) for folder in folders]

    def preview(self, root, identifier, data):
        sources = self._sources(data)
        with self.lock, self.connect(root) as con:
            if self.room(con, identifier)["archivada"]:
                raise JobConflict("Reactiva la sala antes de importar.")
            versions = self.versions(con, identifier)
        records, skipped = [], 0
        for directory, export_root in sources:
            for path in directory.rglob("*"):
                if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(directory):
                    continue
                try:
                    # Detectar informes modificados durante la lectura de la vista previa.
                    before = path.stat()
                    report = read_report(path)
                    if report is None:
                        skipped += 1
                        continue
                    digest = file_hash(path)
                    after = path.stat()
                    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                        raise OSError("Archivo modificado durante la lectura.")
                except InvalidDicomError:
                    if path.suffix.lower() not in {".dcm", ".dicom"}:
                        skipped += 1
                        continue
                    report, digest = None, None
                except (OSError, ValueError, TypeError, EOFError):
                    report, digest = None, None
                if report:
                    version, message = identify(report, versions)
                    entry = {**report, "version": version, "mensaje": message}
                else:
                    entry = {"uid": None, "estudio": None, "fecha": None, "descripcion": "", "eventos": [],
                             "n_eventos": 0, "version": None, "mensaje": "No se pudo leer el archivo como RDSR."}
                records.append({**entry, "ruta": str(path), "sha256": digest, "carpeta": case_folder_name(export_root or directory, path)})
        with self.lock, self.connect(root) as con:
            counts = Counter()
            issue_rows = []
            uid_groups, event_groups, study_groups = {}, {}, {}
            for item in records:
                if item["uid"]:
                    uid_groups.setdefault(item["uid"], []).append(item)
                if item["estudio"]:
                    study_groups.setdefault(item["estudio"], []).append(item)
                for event in item["eventos"]:
                    event_groups.setdefault(event, set()).add(item["uid"])
            names = Counter(r["carpeta"].casefold() for r in records if not r["mensaje"])
            same_export = set()
            for item in records:
                status, message = self.duplicate(con, item, identifier)
                if status is None and item["uid"]:
                    peers = uid_groups[item["uid"]]
                    study = study_groups.get(item["estudio"], [])
                    conflict = (len({peer["sha256"] for peer in peers}) > 1
                                or any(len(event_groups[event]) > 1 for event in item["eventos"])
                                or (len({peer["uid"] for peer in study}) > 1
                                    and any(len(peer["eventos"]) != peer["n_eventos"] or not peer["eventos"] for peer in study)))
                    if conflict:
                        status, message = "revisar", "El lote contiene informes en conflicto o eventos que pueden solaparse."
                    elif item["uid"] in same_export:
                        status, message = "duplicado", "Hay otra copia del mismo informe en el lote."
                    if not item["mensaje"]:
                        same_export.add(item["uid"])
                if status is None and not item["mensaje"]:
                    repeated = self._repeated_folder(con, root, item["carpeta"], identifier, names, item)
                    if repeated:
                        status, message = "revisar", repeated
                item["estado"] = status or ("revisar" if item["mensaje"] else "pendiente")
                item["mensaje"] = message or item["mensaje"]
                counts[item["estado"]] += 1
                if item["estado"] in {"revisar", "duplicado"} and len(issue_rows) < 10:
                    issue_rows.append({"archivo": item["carpeta"] + "/" + Path(item["ruta"]).name, "mensaje": item["mensaje"]})
            now = monotonic()
            self.previews = {key: value for key, value in self.previews.items() if now - value[0] < 1800}
            if len(self.previews) >= 8:
                self.previews.pop(next(iter(self.previews)))
            token = uuid4().hex
            self.previews[token] = (now, Path(root).resolve(), identifier, [v["id"] for v in versions], records)
            return {"token": token, "recuentos": dict(counts), "omitidos": skipped, "incidencias": issue_rows}

    @staticmethod
    def _repeated_folder(con, root, folder, room, records=(), item=None):
        """Aviso si el identificador (nombre de carpeta) ya lo usa otro procedimiento de la misma sala."""
        if records and records[folder.casefold()] > 1:
            return f"El identificador «{folder}» está repetido en la exportación: renombra una de las carpetas."
        used = con.execute("""SELECT 1 FROM procedimientos WHERE sala=? AND lower(carpeta)=lower(?)
                              AND estado NOT IN ('duplicado','resuelto')""", (room, folder)).fetchone()
        name = con.execute("SELECT nombre FROM salas WHERE id=?", (room,)).fetchone()[0]
        if used or (room_dir(root, name) / folder).exists():
            return f"Ya existe en esta sala un procedimiento con el identificador «{folder}»: renómbralo en la exportación."
        return ""

    @staticmethod
    def _free_folder(con, root, folder, room):
        """Nombre de carpeta libre en todas las salas. Si otra sala ya usa el identificador, se le añade el nombre
        de esta sala, porque los resultados se guardan por nombre de carpeta."""
        name = room_dir(root, con.execute("SELECT nombre FROM salas WHERE id=?", (room,)).fetchone()[0]).name
        def taken(candidate):
            if con.execute("""SELECT 1 FROM procedimientos WHERE lower(carpeta)=lower(?)
                              AND estado NOT IN ('duplicado','resuelto')""", (candidate,)).fetchone():
                return True
            try:
                return casos.resolve_case(root, candidate).is_dir()
            except (FileNotFoundError, PermissionError):
                return False
        if not taken(folder):
            return folder
        base = f"{folder} ({name})"
        candidate, n = base, 2
        while taken(candidate):
            candidate, n = f"{base} {n}", n + 1
        return candidate

    @staticmethod
    def _incoming_path(root, case_id):
        incoming = room_area(root) / "entradas"
        if incoming.resolve() != incoming or incoming.is_symlink():
            raise PermissionError("La carpeta de entradas debe estar bajo el área de salas.")
        incoming.mkdir(exist_ok=True)
        path = incoming / (case_id + ".dcm")
        if path.resolve() != path or path.is_symlink():
            raise PermissionError("La entrada del procedimiento no es segura.")
        return path

    def enqueue(self, root, identifier, token, *, calculate=True):
        if not isinstance(token, str):
            raise ValueError("Prepara una vista previa antes de importar.")
        counts = Counter()
        imported = []
        with self.lock:
            with self.connect(root) as con:
                if self.room(con, identifier)["archivada"]:
                    raise JobConflict("Reactiva la sala antes de importar.")
                preview = self.previews.get(token)
                if not preview or preview[1:3] != (Path(root).resolve(), identifier) or monotonic() - preview[0] >= 1800:
                    raise ValueError("La vista previa ha caducado. Vuelve a revisar la carpeta.")
                if preview[3] != [v["id"] for v in self.versions(con, identifier)]:
                    raise JobConflict("La configuración de sala cambió. Vuelve a revisar la carpeta.")
                busqueda.room_index(con)
                for item in preview[4]:
                    state, message = self.duplicate(con, item, identifier)
                    state, message = state or item["estado"], message or item["mensaje"]
                    if state == "duplicado":
                        counts[state] += 1
                        continue
                    already_review = state == "revisar" and con.execute("""SELECT 1 FROM procedimientos WHERE sala=?
                        AND estado='revisar' AND ruta=? AND sha256 IS ? AND mensaje=?""",
                        (identifier, item["ruta"], item["sha256"], message)).fetchone()
                    if already_review:
                        counts["duplicado"] += 1
                        continue
                    case_id = uuid4().hex
                    if state == "pendiente":
                        repeated = self._repeated_folder(con, root, item["carpeta"], identifier)
                        if repeated:
                            state, message = "revisar", repeated
                        else:
                            item = dict(item, carpeta=self._free_folder(con, root, item["carpeta"], identifier))
                    if state == "pendiente":
                        source = self._incoming_path(root, case_id)
                        try:
                            with Path(item["ruta"]).open("rb") as original, source.open("xb") as copy:
                                shutil.copyfileobj(original, copy)
                            if file_hash(source) != item["sha256"]:
                                raise ValueError("El informe cambió después de la vista previa.")
                        except (OSError, ValueError):
                            source.unlink(missing_ok=True)
                            state, message = "revisar", "No se pudo conservar el RDSR. Revisa la exportación y vuelve a importarlo."
                    con.execute("""INSERT INTO procedimientos
                        (id,sala,version,estado,mensaje,ruta,sha256,uid,estudio,fecha,descripcion,n_eventos,carpeta)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (case_id, identifier, item["version"], state, message, item["ruta"], item["sha256"], item["uid"],
                         item["estudio"], item["fecha"], item["descripcion"], item["n_eventos"],
                         item["carpeta"] if state == "pendiente" else None))
                    con.execute("INSERT INTO claves_busqueda VALUES (?,?)", (case_id, item.get("clave_busqueda")))
                    if state == "pendiente":
                        con.execute("""UPDATE procedimientos SET estado='resuelto',
                                    mensaje='Se importó el informe tras revisar la exportación.'
                                    WHERE sala=? AND ruta=? AND estado='revisar'""", (identifier, item["ruta"]))
                        con.executemany("INSERT INTO eventos VALUES (?,?)", [(event, case_id) for event in item["eventos"]])
                    if state == "pendiente":
                        imported.append(case_id)
                    if state == "pendiente" and not calculate:
                        con.execute("UPDATE procedimientos SET estado='importado' WHERE id=?", (case_id,))
                        state = "importado"
                    counts[state] += 1
            # Lo importado queda ya en la carpeta de su sala (salas/<sala>/<identificador>), aunque no se calcule
            # todavía. Si algo falla aquí, se reintenta al calcular.
            for case_id in imported:
                try:
                    with self.connect(root) as con:
                        item = dict(con.execute("""SELECT p.*, v.opciones, v.sha256 AS perfil_sha256, s.nombre
                            FROM procedimientos p JOIN versiones v ON p.version=v.id JOIN salas s ON p.sala=s.id
                            WHERE p.id=?""", (case_id,)).fetchone())
                    self._materialize(root, item)
                except (OSError, ValueError, KeyError, TypeError, JobConflict):
                    LOG.warning("No se pudo preparar la carpeta del procedimiento %s al importarlo.", case_id)
            self.previews.pop(token, None)
        self.wake.set()
        return dict(counts)

    def calculate_new(self, root, identifier):
        with self.lock, self.connect(root) as con:
            room = self.room(con, identifier)
            if room["archivada"]:
                raise JobConflict("Reactiva la sala antes de calcular.")
            count = con.execute("""UPDATE procedimientos SET estado='pendiente',mensaje=''
                WHERE sala=? AND estado='importado' AND intento=0""", (identifier,)).rowcount
        self.wake.set()
        return {"encolados": count}

    def calculate_one(self, root, identifier, case_id):
        with self.lock, self.connect(root) as con:
            if self.room(con, identifier)["archivada"]:
                raise JobConflict("Reactiva la sala antes de calcular.")
            changed = con.execute("""UPDATE procedimientos SET estado='pendiente',mensaje=''
                WHERE sala=? AND id=? AND estado='importado' AND intento=0""",
                (identifier, case_id)).rowcount
            if not changed:
                raise JobConflict("El procedimiento ya está en cola o ya se ha intentado calcular.")
        self.wake.set()
        return {"encolados": 1}

    def remove_procedures(self, root, identifier, ids):
        if not isinstance(ids, list) or not ids or len(ids) > 500 or any(not isinstance(i,str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Selecciona entre 1 y 500 procedimientos distintos.")
        with self.lock, self.connect(root) as con:
            self.room(con, identifier)
            folders = {}
            for case_id in ids:
                row = con.execute("SELECT estado, carpeta FROM procedimientos WHERE sala=? AND id=?",
                                  (identifier,case_id)).fetchone()
                if not row:
                    raise ValueError("Algún procedimiento ya no está en esta sala.")
                if row[0] in {"calculando", "pendiente"}:
                    raise JobConflict("Cancela los procedimientos en cola o en cálculo antes de eliminarlos.")
                folders[case_id] = folder_of({"id": case_id, "carpeta": row[1]})
            room_name = self.room(con, identifier)["nombre"]
            from .resultados import database_path
            root = Path(root).resolve()
            targets = []
            for case_id in ids:
                if len(case_id) != 32 or any(c not in "0123456789abcdef" for c in case_id):
                    raise ValueError("Identificador de procedimiento inválido.")
                target = case_location(root, {"id": case_id, "carpeta": folders[case_id]}, room_name)
                if target.resolve() != target or target.is_symlink() or (os.name == "nt" and bool(target.stat(follow_symlinks=False).st_file_attributes & 1024) if target.exists() else False):
                    raise PermissionError("La carpeta del procedimiento no es segura.")
                if target.exists():
                    marker = casos.read_object(casos.case_file(target, MARKER))
                    if marker.get("procedimiento") != case_id or marker.get("sala") != identifier:
                        raise JobConflict("La carpeta no pertenece al procedimiento seleccionado.")
                    if any(p.is_symlink() or (os.name == "nt" and bool(p.stat(follow_symlinks=False).st_file_attributes & 1024)) for p in target.rglob("*")):
                        raise PermissionError("El procedimiento contiene enlaces externos.")
                targets.append((case_id,target,self._incoming_path(root,case_id)))
            db = database_path(root)
            if db.is_file():
                con.execute("ATTACH DATABASE ? AS resultados", (str(db),))
            moved = []
            trash = room_area(root) / (".retirada-" + uuid4().hex)
            trash.mkdir()
            try:
                con.execute("BEGIN IMMEDIATE")
                indexed = db.is_file() and con.execute("SELECT 1 FROM resultados.sqlite_master WHERE name='casos'").fetchone()
                for case_id, target, retained in targets:
                    for original in (target, retained):
                        if original.exists():
                            staged = trash / (case_id + (".dcm" if original == retained else ""))
                            original.rename(staged)
                            moved.append((original, staged))
                    if indexed:
                        con.execute("DELETE FROM resultados.casos WHERE caso_id=?", (folders[case_id],))
                    con.execute("DELETE FROM eventos WHERE procedimiento=?", (case_id,))
                    con.execute("DELETE FROM intentos WHERE procedimiento=?", (case_id,))
                    con.execute("DELETE FROM procedimientos WHERE id=? AND sala=?", (case_id,identifier))
                con.commit()
            except Exception:
                con.rollback()
                for original, staged in reversed(moved):
                    staged.rename(original)
                raise
            try:
                shutil.rmtree(trash)
            except OSError:
                LOG.warning("Quedan archivos pendientes de limpiar en %s", trash)
        return {"eliminados":len(ids)}

    def retry(self, root, identifier, case_id):
        with self.lock, self.connect(root) as con:
            if self.room(con, identifier)["archivada"]:
                raise JobConflict("Reactiva la sala antes de reintentar.")
            item = con.execute("SELECT estado FROM procedimientos WHERE id=? AND sala=?", (case_id, identifier)).fetchone()
            if not item or item[0] not in RETRYABLE:
                raise ValueError("Solo se pueden reintentar cálculos fallidos, interrumpidos o cancelados.")
            con.execute("UPDATE procedimientos SET estado='pendiente',mensaje='' WHERE id=?", (case_id,))
        self.wake.set()

    def cancel(self, root, identifier, case_id):
        with self.lock, self.connect(root) as con:
            item = con.execute("SELECT estado FROM procedimientos WHERE id=? AND sala=?", (case_id, identifier)).fetchone()
            if not item:
                raise FileNotFoundError("Procedimiento no encontrado.")
            if item[0] == "pendiente":
                con.execute("UPDATE procedimientos SET estado='cancelado',mensaje='Cancelado antes de empezar.' WHERE id=?", (case_id,))
            elif (Path(root).resolve(), identifier, case_id) in self.active:
                self.server.jobs.cancel(self.active[(Path(root).resolve(), identifier, case_id)])
            else:
                raise JobConflict("El procedimiento no se está ejecutando o todavía está preparando sus archivos.")

    def _claim(self):
        if any(job["tipo"] == "reconstruir_base" and job["estado"] in {"en_cola", "ejecutando"}
               for job in self.server.jobs.list()):
            return None
        for root in sorted(self.roots):
            with self.connect(root) as con:
                row = con.execute("""SELECT p.*, v.opciones, v.sha256 AS perfil_sha256, s.nombre
                    FROM procedimientos p JOIN versiones v ON p.version=v.id JOIN salas s ON p.sala=s.id
                    WHERE p.estado='pendiente' AND s.pausada=0 AND s.archivada=0 ORDER BY p.rowid LIMIT 1""").fetchone()
                if row:
                    item = dict(row)
                    item["intento"] += 1
                    con.execute("UPDATE procedimientos SET estado='calculando',intento=?,perfil_calculo=? WHERE id=?",
                                (item["intento"], item["perfil_sha256"], item["id"]))
                    con.execute("INSERT INTO intentos VALUES (?,?,NULL,'calculando',NULL)", (item["id"], item["intento"]))
                    return root, item
        return None

    def _materialize(self, root, item):
        target = case_location(root, item, item.get("nombre"))
        if target.resolve() != target or target.is_symlink():
            raise PermissionError("La carpeta del procedimiento no es segura.")
        if target.exists():
            marker = casos.read_object(casos.case_file(target, MARKER))
            if marker.get("procedimiento") != item["id"]:
                raise JobConflict("Ya existe una carpeta con el identificador de este procedimiento.")
            profile = room_area(root) / item["version"] / "equipo.json"
            if (marker.get("version") != item["version"] or profile.resolve() != profile
                    or file_hash(profile) != item["perfil_sha256"]
                    or file_hash(casos.case_file(target, "rdsr.dcm")) != item["sha256"]):
                raise ValueError("El perfil o RDSR ha cambiado desde la importación. Revisa las entradas.")
            return target
        home = room_area(root)
        source = home / item["version"] / "equipo.json"
        if source.resolve() != source or file_hash(source) != item["perfil_sha256"]:
            raise ValueError("La copia del perfil de sala ya no coincide con la versión registrada.")
        with TemporaryDirectory(prefix=".importar-", dir=home) as temporary:
            stage = Path(temporary) / "caso"
            stage.mkdir()
            rdsr = stage / "rdsr.dcm"
            retained = self._incoming_path(root, item["id"])
            shutil.copyfile(retained, rdsr)
            if file_hash(rdsr) != item["sha256"]:
                raise ValueError("El archivo de la exportación cambió después de la vista previa.")
            casos.write_object(stage / MARKER, {"sala": item["sala"], "procedimiento": item["id"], "version": item["version"]})
            casos.write_object(stage / "_dermadose_app.json", json.loads(item["opciones"]))
            casos.write_object(stage / "datos_informe.json", {"sala": item["nombre"]})
            target.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(target)
        try:
            retained.unlink(missing_ok=True)
        except OSError:
            LOG.warning("No se pudo retirar una copia temporal de entrada de salas.")
        return target

    def _finish(self, root, item, state, message=""):
        with self.lock, self.connect(root) as con:
            con.execute("UPDATE procedimientos SET estado=?,mensaje=? WHERE id=?", (state, message, item["id"]))
            con.execute("UPDATE intentos SET estado=?,mensaje=? WHERE procedimiento=? AND numero=?",
                        (state, message, item["id"], item["intento"]))
            self.active.pop((Path(root).resolve(), item["sala"], item["id"]), None)

    def _run(self, root, item):
        try:
            if self.stopping.is_set():
                self._finish(root, item, "interrumpido")
                return
            folder = self._materialize(root, item)
            with self.lock:
                if self.stopping.is_set():
                    self._finish(root, item, "interrumpido")
                    return
                try:
                    job = self.server.jobs.add(folder, self.server.effective_preferences()["paralelo"],
                                               options=casos.option_args(json.loads(item["opciones"])))
                except JobConflict:
                    self._finish(root, item, "pendiente")
                    return
                self.active[(Path(root).resolve(), item["sala"], item["id"])] = job["id"]
                with self.connect(root) as con:
                    con.execute("UPDATE intentos SET trabajo=? WHERE procedimiento=? AND numero=?",
                                (job["id"], item["id"], item["intento"]))
            result = self.server.jobs.wait(job["id"])
        except OSError as exc:
            message = "No se pudo preparar el caso. Comprueba que la exportación, el perfil y el espacio en disco están disponibles."
            if exc.errno == 28 or getattr(exc, "winerror", None) == 112:
                with self.lock, self.connect(root) as con:
                    con.execute("UPDATE salas SET pausada=1 WHERE id=?", (item["sala"],))
                message = "Falta espacio en disco. La cola de esta sala está pausada."
            self._finish(root, item, "error", message)
        except (ValueError, KeyError) as exc:
            self._finish(root, item, "error", str(exc))
        else:
            state = "interrumpido" if self.stopping.is_set() and result["estado"] != "terminado" else result["estado"]
            self._finish(root, item, state, result["error"] or result["fase"])

    def _worker(self, index=0):
        while not self.stopping.is_set():
            try:
                if index == 0:
                    self._ensure_workers()
                if index >= self._limit():      # «paralelo» bajó: este hilo espera
                    self.stopping.wait(1)
                    continue
                with self.lock:
                    picked = self._claim()
                if picked:
                    self._run(*picked)
                    if self.stopping.wait(.1):
                        return
                    continue
            except Exception:
                LOG.exception("Error del gestor de salas")
            self.wake.wait(1)
            self.wake.clear()

    def join(self):
        for thread in list(self.workers):
            thread.join()
        for lease in self.roots.values():
            lease.close()
        self.roots.clear()

    def stop(self):
        self.stopping.set()
        self.wake.set()
