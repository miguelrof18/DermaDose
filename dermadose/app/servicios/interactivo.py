"""Adaptación del visor de fase 1 a la cola y rutas de la aplicación."""

import json
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import quote

from dermadose.visor_servidor import Session, OFFSET_KEYS, VIEWER, HISTORY
from dermadose.app.trabajos import JobConflict, checked_destination
from .resultados import results_folder, contained_file


def _assigned_profile(folder, path):
    """¿Es ``path`` la versión del perfil asignada al caso (copia de la sala o asignación de la carpeta)?"""
    from .casos import assigned_profile
    try:
        profile, _ = assigned_profile(folder)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return profile is not None and not path.is_symlink() and path.resolve() == profile.resolve()


class AppSession(Session):
    def __init__(self, root, case_id, jobs, parallel, base_argv):
        results = results_folder(root, case_id)
        checked_destination(results.parent, results / "posiciones")
        for name in ("resultados.json.gz", "configuracion_efectiva.json"):
            contained_file(results, results / "auditoria" / name)
        # Validar todo lo que Session lee del historial antes de reutilizarlo.
        history = results / "posiciones" / HISTORY
        if history.exists() or history.is_symlink():
            entries = json.loads(contained_file(results, history).read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                raise ValueError("El historial de posiciones no es válido.")
            for entry in entries:
                if not isinstance(entry, dict) or type(entry.get("number")) is not int or entry["number"] < 0:
                    raise ValueError("El historial de posiciones no es válido.")
                path = Path(entry["directory"])
                if entry.get("number") == 0:
                    if path != results:
                        raise PermissionError("La posición original no pertenece al caso.")
                elif not path.is_relative_to(results / "posiciones"):
                    raise PermissionError("La posición no pertenece al caso.")
                checked_destination(results.parent, path)
                if path.exists():
                    contained_file(results, path / "auditoria" / "resultados.json.gz")
        audit_path = contained_file(results, results / "auditoria" / "seleccion_entrada.json")
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        for key in ("source_config", "rdsr"):
            path = Path(audit[key])
            if key == "source_config" and _assigned_profile(results.parent, path):
                continue    # perfil de la sala o asignado al caso: vive fuera de la carpeta del caso
            contained_file(results.parent, path)
        from hashlib import sha256
        expected = audit.get("source_config_sha256")
        if expected and sha256(Path(audit["source_config"]).read_bytes()).hexdigest() != expected:
            raise JobConflict("El perfil ha cambiado desde el cálculo original. Vuelve a calcular el caso antes de mover al paciente.")
        self.input_digests = {}
        for value in (audit.get("source_config"), audit.get("rdsr"), audit.get("mesh"), audit.get("registration_file")):
            if value and Path(value).is_file():
                path = Path(value)
                self.input_digests[path] = sha256(path.read_bytes()).hexdigest()
                if path.suffix.lower() == ".stl" and path.with_suffix(".json").is_file():
                    meta = path.with_suffix(".json")
                    self.input_digests[meta] = sha256(meta.read_bytes()).hexdigest()
        super().__init__(results.parent, results, base_argv)
        for entry in self.history:
            entry["label"] = "Posición original" if entry["number"] == 0 else f"Posición {entry['number']}"
        self.jobs, self.parallel = jobs, parallel
        self.prefix = "/caso/" + quote(case_id, safe="") + "/interactivo"

    def _save(self):
        from .casos import atomic_bytes
        atomic_bytes(self.positions / HISTORY,
                     (json.dumps(self.history, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def directory(self, number):
        try:
            directory = checked_destination(self.folder, super().directory(number))
        except KeyError as exc:
            raise FileNotFoundError("Posición no encontrada.") from exc
        if number != 0 and not directory.is_relative_to(self.positions):
            raise PermissionError("La posición no pertenece al caso.")
        contained_file(self.results, directory / VIEWER)
        contained_file(self.results, directory / "auditoria" / "configuracion_efectiva.json")
        return directory

    def _wait(self, job):
        state = self.jobs.wait(job["id"])
        if state["estado"] != "terminado":
            raise RuntimeError(state["error"] or "El trabajo se ha cancelado.")

    def recalculate(self, offset):
        from dermadose.geometria.reference_frames import manual_offset
        from hashlib import sha256
        if any(not path.is_file() or sha256(path.read_bytes()).hexdigest() != digest
               for path, digest in self.input_digests.items()):
            raise JobConflict("Las entradas han cambiado. Vuelve a calcular el caso antes de probar otra posición.")
        if not isinstance(offset, dict) or set(offset) - set(OFFSET_KEYS):
            raise ValueError("Indique desplazamiento lateral, longitudinal y giro.")
        clean = {key: float(offset.get(key, 0)) for key in OFFSET_KEYS}
        manual_offset({"manual_offset": clean})
        if not self.lock.acquire(blocking=False):
            raise JobConflict("Ya hay un recálculo de esta posición en curso.")
        try:
            number = max(entry["number"] for entry in self.history) + 1
            while (self.positions / f"pos_{number:02d}").exists():
                number += 1
            target = checked_destination(self.folder, self.positions / f"pos_{number:02d}")
            args = [*self.argv, "--sin-base", "--visor", "--rapido", "--sin-informe",
                    "--desplazamiento-lateral-mm", str(clean["lateral_mm"]),
                    "--desplazamiento-longitudinal-mm", str(clean["longitudinal_mm"]),
                    "--giro-deg", str(clean["rotation_deg"])]
            started = perf_counter()
            self._wait(self.jobs.add(self.folder, self.parallel, kind="recalcular_posicion",
                                     options=args, destination=target))
            contained_file(self.results, target / VIEWER)
            entry = self._entry(number, target, clean)
            entry["seconds"] = round(perf_counter() - started, 1)
            self.history.append(entry)
            self._save()
            return entry
        finally:
            self.lock.release()

    def report(self, number):
        directory = self.directory(number)
        path = directory / "informe_dosimetrico.pdf"
        if not path.is_file():
            self._wait(self.jobs.add(self.folder, self.parallel, kind="informe_posicion", destination=directory))
        return contained_file(self.results, path)

    def page(self, number):
        html = super().page(number).decode("utf-8")
        # Se conserva el visor original; solo se adaptan sus URL y cabecera local.
        html = re.sub(r'(["\x27`])/(api/(?:datos|historial|recalcular)|visor|informe)(?=[/"\x27`])',
                      lambda match: match[1] + self.prefix + "/" + match[2], html)
        html = html.replace('"Content-Type": "application/json"',
                            '"Content-Type": "application/json", "X-DermaDose": "1"')
        html = html.replace("result.error || reply.statusText", "result.error?.mensaje || result.error || reply.statusText")
        return html.encode("utf-8")


class Sessions:
    def __init__(self):
        from threading import Lock
        self.lock, self.sessions = Lock(), {}

    def get(self, root, case_id, jobs, parallel):
        from .casos import read_object, option_args, case_file, working_root
        folder = results_folder(root, case_id)
        stamp = tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in (
            contained_file(folder, folder / "auditoria" / "resultados.json.gz"),
            contained_file(folder, folder / "auditoria" / "seleccion_entrada.json")))
        key = (str(Path(root).resolve()), case_id)
        with self.lock:
            cached = self.sessions.get(key)
            if cached is None or cached[0] != stamp:
                options = read_object(case_file(working_root(folder), "_dermadose_app.json"))
                # Las opciones explícitas de colocación del cálculo se reconstruyen desde la auditoría.
                args = option_args({key: value for key, value in options.items()
                                    if key not in {"informe", "visor", "rapido"}})
                cached = (stamp, AppSession(root, case_id, jobs, parallel, args))
                self.sessions[key] = cached
            cached[1].parallel = parallel
            return cached[1]
