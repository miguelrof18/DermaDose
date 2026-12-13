"""Relevo local entre dos lanzadores de la misma instalación y puerto."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from threading import Event, Thread
from time import time
from uuid import uuid4

from .config_app import config_path
from .trabajos import ACTIVE


def revision():
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix in {".py", ".js", ".css", ".html"} and path.is_file():
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _paths(port):
    install = hashlib.sha256(os.fsencode(os.path.normcase(Path(__file__).resolve().parent))).hexdigest()[:20]
    base = config_path().parent / f"instancia-{install}-{port}"
    return base.with_suffix(".json"), base.with_suffix(".solicitud")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as tmp:
        json.dump(data, tmp)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def request_handover(port, old, current):
    marker, request = _paths(port)
    owner = _read(marker)
    if not old or owner.get("revision") != old or not owner.get("id"):
        return False
    _write(request, dict(id=owner["id"], revision=current, expires=time()+6))
    return True


def _idle(server):
    """Comprobar también la ventana entre reservar una sala y dar de alta el trabajo."""
    rooms, jobs = server.rooms, server.jobs
    with rooms.lock, jobs.lock:
        if rooms.active or jobs.running or jobs.pending or any(j["estado"] in ACTIVE for j in jobs.list()):
            return False
        for root in rooms.roots:
            with rooms.connect(root) as con:
                if con.execute("""SELECT 1 FROM procedimientos p JOIN salas s ON s.id=p.sala
                    WHERE p.estado='calculando' OR
                    (p.estado='pendiente' AND s.pausada=0 AND s.archivada=0) LIMIT 1""").fetchone():
                    return False
        jobs.closed = True
        rooms.stop()
        return True


class Handover:
    def __init__(self, server):
        self.server = server
        self.marker, self.request = _paths(server.server_port)
        self.token = uuid4().hex
        self.done = Event()

    def start(self):
        _write(self.marker, dict(id=self.token, revision=self.server.revision))
        Thread(target=self._watch, daemon=True, name="dermadose-relevo").start()

    def _watch(self):
        while not self.done.wait(.4):
            try:
                if not self.request.is_file():
                    continue
                data = _read(self.request)
                if data.get("id") != self.token or float(data.get("expires", 0)) < time():
                    continue
                if data.get("revision") == self.server.revision or data.get("revision") != revision():
                    continue
                if _idle(self.server):
                    self.server.shutdown()
                    return
            except (OSError, sqlite3.Error, ValueError, TypeError):
                continue

    def close(self):
        self.done.set()
        for path in (self.request, self.marker):
            try:
                if _read(path).get("id") == self.token:
                    path.unlink(missing_ok=True)
            except OSError:
                pass
