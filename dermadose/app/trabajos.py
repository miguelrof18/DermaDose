"""Cola de cálculos aislados que publica resultados solo tras finalizar."""

from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from threading import RLock, Thread, Event
from uuid import uuid4

from .energia import SinSuspension
from .rutas import extended_path

ACTIVE = {"en_cola", "ejecutando"}


class JobConflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Job:
    folder: Path
    tipo: str = "calcular"
    options: tuple[str, ...] = ()
    id: str = field(default_factory=lambda: uuid4().hex)
    estado: str = "en_cola"
    inicio: str | None = None
    fin: str | None = None
    fase: str = "En cola"
    codigo_salida: int | None = None
    error: str | None = None
    cancelled: bool = False
    process: subprocess.Popen | None = None
    destination: Path | None = None
    done: Event = field(default_factory=Event)

    @property
    def directory(self):
        from .servicios.casos import working_root
        root = self.folder if self.tipo == "reconstruir_base" else working_root(self.folder)
        return root / "_dermadose_app" / "trabajos"

    def snapshot(self):
        return {key: getattr(self, key) for key in ("id", "estado", "inicio", "fin", "fase", "codigo_salida", "error")} | {
            "caso": self.folder.name, "tipo": self.tipo,
            "perfil_id": "biblioteca/" + self.destination.name if self.tipo == "caracterizar" and self.estado == "terminado" else None}


def command(folder, output):
    from .servicios.casos import assigned_profile

    args = [sys.executable, "-u", "-m", "dermadose.caso", str(folder), "--mesh", "auto", "--salida", str(output), "--sin-base"]
    profile, _ = assigned_profile(folder)
    if profile is not None:
        args.extend(("--config", str(profile)))
    return args


def characterization_command(source, stage):
    return [sys.executable, "-u", "-m", "dermadose.perfil", str(source), "--caracterizar", "--salida", str(stage / "perfil.json"), "--tablas", str(stage / "tablas")]


def publish(folder, staging):
    from dermadose.salida.base_datos import registrar_caso

    from .servicios.casos import working_root
    database = working_root(folder) / "dermadose.sqlite"
    if database.resolve() != database:
        raise PermissionError("La base debe estar dentro de la carpeta de casos.")
    target = folder / "resultados"
    backup = staging / "anterior"
    if target.is_symlink() or target.resolve().parent != folder:
        raise PermissionError("La carpeta de resultados debe pertenecer al caso.")
    had_results = target.exists()
    if had_results:
        target.rename(backup)
    try:
        (staging / "resultados").rename(target)
        try:
            registrar_caso(target, database)
        except Exception:
            target.rename(staging / "resultados")
            raise
    except Exception:
        if had_results:
            backup.rename(target)
        raise


class Jobs:
    def __init__(self, build_command=command, publish_results=publish, awake=None):
        self.build_command = build_command
        # Mientras haya trabajos, Windows no suspende el equipo por inactividad.
        self.awake = awake if awake is not None else SinSuspension()
        self.publish_results = publish_results
        self.lock = RLock()
        self.pending = deque()
        self.history = OrderedDict()
        self.running = {}
        self.parallel = 1
        self.closed = False

    def add(self, folder, parallel, *, kind="calcular", options=(), destination=None):
        with self.lock:
            if self.closed or any(j.estado in ACTIVE and (j.folder == folder or
                    j.tipo == "reconstruir_base" or kind == "reconstruir_base") for j in self.history.values()):
                raise JobConflict("Ya hay un cálculo activo para este caso o la cola está cerrada.")
            job = Job(folder, kind, tuple(options))
            job.destination = Path(destination) if destination is not None else None
            self.history[job.id] = job
            self.pending.append(job)
            self.parallel = parallel
            self._schedule()
            return job.snapshot()

    def add_batch(self, cases, parallel):
        """Comprobar el lote completo antes de encolar cualquier cálculo."""
        with self.lock:
            cases = list(cases)
            folders = {folder for folder, _ in cases}
            if self.closed or len(folders) != len(cases) or any(
                    job.estado in ACTIVE and (job.folder in folders or job.tipo == "reconstruir_base")
                    for job in self.history.values()):
                raise JobConflict("Hay casos del lote con un cálculo activo. No se ha encolado ningún caso.")
            jobs = [Job(folder, options=tuple(options)) for folder, options in cases]
            for job in jobs:
                self.history[job.id] = job
                self.pending.append(job)
            self.parallel = parallel
            self._schedule()
            return [job.snapshot() for job in jobs]

    def _schedule(self):
        while self.pending and not self.closed and len(self.running) < self.parallel:
            job = self.pending.popleft()
            if job.cancelled:
                continue
            thread = Thread(target=self._run, args=(job,))
            self.running[job.id] = thread
            job.estado, job.inicio, job.fase = "ejecutando", now(), "Preparando entradas"
            thread.start()
        self._keep_awake()

    def _keep_awake(self):
        self.awake.set(not self.closed and bool(self.running or any(not job.cancelled for job in self.pending)))

    def _run(self, job):
        from .servicios.casos import working_root
        stage = job.folder / ("._dermadose_" + job.id)
        stage = extended_path(stage)
        stage_created = False
        try:
            if job.directory.resolve() != job.directory:
                raise PermissionError("La carpeta de trabajos debe estar dentro de la carpeta de casos.")
            job.directory.mkdir(parents=True, exist_ok=True)
            stage.mkdir()
            stage_created = True
            if job.tipo == "caracterizar":
                args = characterization_command(job.options[0], stage)
            elif job.tipo in {"informe", "informe_posicion"}:
                source = job.destination if job.tipo == "informe_posicion" else job.folder / "resultados"
                checked_destination(job.folder, source)
                args = [sys.executable, "-u", "-m", "dermadose.informe", str(source),
                        "--salida", str(stage / "informe_dosimetrico.pdf")]
            elif job.tipo == "acumulado":
                args = [sys.executable, "-u", "-m", "dermadose.acumulado", "--base",
                        str(working_root(job.folder) / "dermadose.sqlite"), "--caso", job.folder.name,
                        "--salida", str(stage / "acumulado"), *job.options]
            elif job.tipo == "reconstruir_base":
                args = [sys.executable, "-u", "-m", "dermadose.app.servicios.reconstruir",
                        str(job.folder), str(stage / "dermadose.sqlite")]
            else:
                args = self.build_command(job.folder, stage / "resultados")
                args.extend(job.options)
                if job.tipo == "comprobar":
                    args.append("--prepare-only")
            with (job.directory / (job.id + ".log")).open("x", encoding="utf-8", buffering=1) as log:
                log.write("Orden: " + subprocess.list2cmdline(args) + "\nDirectorio: " + str(job.folder) + "\n")
                with self.lock:
                    if job.cancelled:
                        return
                    job.process = subprocess.Popen(
                        args, cwd=job.folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                        start_new_session=os.name != "nt",
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    )
                with job.process.stdout as output:
                    for line in output:
                        log.write(line)
                        with self.lock:
                            if line.startswith("Calculando ") or line.startswith("Generando "):
                                job.fase = line.strip()
                            if "ERROR CONTROLADO:" in line or line.startswith("ERROR:"):
                                job.error = line.split(":", 1)[1].strip()
                job.codigo_salida = job.process.wait()
            with self.lock:
                if job.cancelled:
                    return
                if job.codigo_salida:
                    raise RuntimeError(job.error or "El cálculo terminó con error. Consulte el registro.")
                job.fase = "Guardando resultados"
                if job.tipo == "calcular":
                    self.publish_results(job.folder, stage)
                elif job.tipo in {"informe", "informe_posicion"}:
                    source = job.destination if job.tipo == "informe_posicion" else job.folder / "resultados"
                    target = checked_destination(job.folder, source / "informe_dosimetrico.pdf")
                    (stage / target.name).replace(target)
                elif job.tipo == "recalcular_posicion":
                    target = checked_destination(job.folder, job.destination)
                    if target.exists():
                        raise JobConflict("La posición ya existe; no se sustituirá.")
                    (stage / "resultados").rename(target)
                elif job.tipo == "acumulado":
                    target = checked_destination(job.folder, job.folder / "resultados" / "acumulado")
                    backup = stage / "anterior"
                    if target.exists():
                        target.rename(backup)
                    try:
                        (stage / "acumulado").rename(target)
                    except Exception:
                        if backup.exists():
                            backup.rename(target)
                        raise
                elif job.tipo == "caracterizar":
                    import json
                    target = job.destination
                    if target.parent != job.folder or target.exists() or target.is_symlink():
                        raise JobConflict("El perfil de salida ya existe.")
                    table_name = "_tablas_" + job.id
                    data = json.loads((stage / "perfil.json").read_text(encoding="utf-8"))
                    data["beam"]["spectral_dataset"] = table_name
                    (stage / "perfil.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                    tables = job.folder / table_name
                    (stage / "tablas").rename(tables)
                    try:
                        (stage / "perfil.json").rename(target)
                    except Exception:
                        tables.rename(stage / "tablas")
                        raise
                elif job.tipo == "reconstruir_base":
                    from .servicios.resultados import database_path
                    (stage / "dermadose.sqlite").replace(database_path(job.folder))
                job.estado = "terminado"
        except Exception as exc:
            with self.lock:
                if not job.cancelled:
                    job.estado, job.error = "error", str(exc)
        finally:
            # Preserve a backup if restoring it failed.
            if stage_created and (not (stage / "anterior").exists() or job.estado == "terminado"):
                shutil.rmtree(stage, ignore_errors=True)
            with self.lock:
                if job.cancelled:
                    job.estado = "cancelado"
                job.fin = now()
                job.fase = {"terminado": "Terminado", "cancelado": "Cancelado", "error": "Error"}[job.estado]
                job.done.set()
                self.running.pop(job.id)
                finished = [key for key, item in self.history.items() if item.estado not in ACTIVE]
                for key in finished[:-50]:
                    self.history.pop(key)
                self._schedule()

    def list(self):
        with self.lock:
            return [job.snapshot() for job in reversed(self.history.values())]

    def _get(self, job_id):
        if job_id not in self.history:
            raise FileNotFoundError("No existe ese trabajo.")
        return self.history[job_id]

    def get(self, job_id):
        with self.lock:
            return self._get(job_id).snapshot()

    def wait(self, job_id):
        with self.lock:
            job = self._get(job_id)
        job.done.wait()
        return job.snapshot()

    def log(self, job_id, start):
        with self.lock:
            job = self._get(job_id)
            path = job.directory / (job.id + ".log")
            terminal = job.estado not in ACTIVE
        try:
            with path.open(encoding="utf-8") as stream:
                from itertools import islice
                lines = [line.rstrip("\r\n") for line in islice(stream, start, start + 300) if line.endswith("\n")]
        except FileNotFoundError:
            lines = []
        return {"lineas": lines, "siguiente": start + len(lines), "terminado": terminal and len(lines) < 300}

    def cancel(self, job_id):
        with self.lock:
            job = self._get(job_id)
            if job.estado not in ACTIVE:
                return job.snapshot()
            job.cancelled = True
            if job.estado == "en_cola":
                self.pending.remove(job)
                job.estado, job.fin, job.fase = "cancelado", now(), "Cancelado"
                job.done.set()
                self._keep_awake()
            elif job.process is not None and job.process.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(job.process.pid)], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW, check=False)
                    if job.process.poll() is None:
                        job.process.kill()
                else:
                    try:
                        os.killpg(job.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            return job.snapshot()

    def close(self):
        with self.lock:
            self.closed = True
            for job in list(self.history.values()):
                self.cancel(job.id)
            threads = list(self.running.values())
            self.awake.set(False)
        for thread in threads:
            thread.join()


def checked_destination(folder, path):
    """Todo resultado auxiliar debe quedar en resultados del caso, sin enlaces."""
    root = Path(folder).resolve() / "resultados"
    path = Path(path)
    if path.resolve() != path or not path.is_relative_to(root) or root.resolve() != root:
        raise PermissionError("El resultado debe pertenecer al caso.")
    return path
