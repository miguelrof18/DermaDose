"""Visor 3D interactivo con recálculo: servidor local para mover al paciente sobre el tablero.

``python -m dermadose.caso CARPETA --visor-interactivo`` calcula el caso como siempre y abre su
visor desde un servidor local (solo en este ordenador, 127.0.0.1). En el visor aparece un panel
«Posición sobre el tablero» con el tablero y la colchoneta dibujados: se elige un desplazamiento
lateral, longitudinal y un giro, se pulsa «Recalcular» y el programa repite el cálculo completo con
el paciente desplazado (mismo motor, mismo perfil). Cada posición se guarda como variante del caso
en ``resultados/posiciones/`` con su desplazamiento en la auditoría; las variantes no se registran
en la base SQLite. Solo usa la biblioteca estándar de Python.
"""
from __future__ import annotations

import json
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

VIEWER = "mapa_3d_interactivo.html"
HISTORY = "historial.json"
OFFSET_KEYS = ("lateral_mm", "longitudinal_mm", "rotation_deg")


def _read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def variant_argv(base_argv: list[str], audit: dict) -> list[str]:
    """Órdenes del caso original sin las opciones interactivas, con las entradas ya elegidas."""
    drop_flags = {"--interactive", "--open-viewer", "--visor-interactivo", "--visor", "--prepare-only"}
    drop_values = {"--config", "--rdsr", "--mesh", "--salida", "--base", "--desplazamiento-lateral-mm",
                   "--desplazamiento-longitudinal-mm", "--giro-deg", "--puerto"}
    argv, skip = [], False
    for item in base_argv:
        if skip:
            skip = False
            continue
        key = item.split("=", 1)[0]
        if key in drop_flags:
            continue
        if key in drop_values:
            skip = "=" not in item
            continue
        argv.append(item)
    mesh = {"phantom": "icrp", "xcat": "xcat"}.get(audit.get("mesh_choice"), audit.get("mesh"))
    return argv + ["--config", audit["source_config"], "--rdsr", audit["rdsr"], "--mesh", str(mesh)]


def table_outline(results: Path) -> dict | None:
    """Tablero, colchoneta y transformaciones TC -> tablero de esta variante, para el modo de edición.

    ``table``/``mattress``: esquinas en las coordenadas de la malla del visor (TC/LPS). ``frames``:
    ``current`` (TC -> tablero con el desplazamiento de esta variante), ``original`` (sin desplazamiento),
    el pivote del giro en el tablero y el desplazamiento actual, para mover al paciente en el visor.
    """
    from dermadose.geometria.reference_frames import ct_to_table, manual_offset, support_lift_mm
    config = _read_json(results/"auditoria"/"configuracion_efectiva.json")
    registration = config.get("patient", {}).get("ct_registration")
    table = config.get("geometry", {}).get("table_calibration", {})
    if not registration or "anchor_table_mm" not in registration or not table.get("length_mm"):
        return None
    current, _ = ct_to_table(registration)
    original, _ = ct_to_table({k: v for k, v in registration.items() if k != "manual_offset"})
    inverse = np.linalg.inv(current)
    length, width = float(table["length_mm"]), float(table.get("width_mm", 500.))
    thickness = float(table.get("thickness_mm", 30.))
    mattress = max(0., -float(registration["anchor_table_mm"][1]))
    pivot = np.asarray(registration["anchor_table_mm"], dtype=float) - np.array([0., support_lift_mm(registration), 0.])
    offset = manual_offset(registration) or {k: 0. for k in OFFSET_KEYS}

    def box(y_top, y_bottom):
        corners = [(x, y, z) for y in (y_top, y_bottom) for z in (0., -length) for x in (-width/2, width/2)]
        points = np.c_[np.asarray(corners), np.ones(8)] @ inverse.T
        return np.round(points[:, :3], 2).tolist()

    return {"table": box(0., thickness), "mattress": box(-mattress, 0.) if mattress > 0 else None,
            "mattress_mm": mattress, "length_mm": length, "width_mm": width,
            "frames": {"current": np.round(current, 9).tolist(), "original": np.round(original, 9).tolist(),
                       "pivot_mm": np.round(pivot, 3).tolist(), "offset": offset}}


class Session:
    """Estado del servidor: el caso, sus variantes y el cálculo en curso."""

    def __init__(self, folder: Path, results: Path, base_argv: list[str]):
        self.folder, self.results = Path(folder), Path(results)
        self.positions = self.results/"posiciones"
        self.positions.mkdir(parents=True, exist_ok=True)
        self.audit = _read_json(self.results/"auditoria"/"seleccion_entrada.json")
        self.argv = variant_argv(base_argv, self.audit)
        self.lock = threading.Lock()
        history_path = self.positions/HISTORY
        self.history = _read_json(history_path) if history_path.is_file() else []
        # La posición 0 es siempre el caso tal como lo coloca el perfil (centrado, con los hombros del maniquí a la
        # distancia del perfil del borde de cabecera): se rehace en cada sesión. Las posiciones de prueba de un cálculo anterior del
        # caso ya no corresponden a él y salen de la lista.
        base_offset = self.audit.get("placement", {}).get("manual_offset") or {}
        base_time = (self.results/"auditoria"/"resultados.json.gz").stat().st_mtime
        variants = [h for h in self.history if h.get("number", 0) > 0 and Path(h["directory"]).is_dir()
                    and (Path(h["directory"])/"auditoria"/"resultados.json.gz").stat().st_mtime >= base_time]
        self.history = [self._entry(0, self.results, {k: float(base_offset.get(k, 0.)) for k in OFFSET_KEYS})] + variants
        self._save()

    def _entry(self, number: int, directory: Path, offset: dict) -> dict:
        import gzip
        with gzip.open(directory/"auditoria"/"resultados.json.gz", "rt", encoding="utf-8") as handle:
            summary = json.load(handle)
        return {"number": number, "directory": str(directory), "offset": offset,
                "psd_mgy": round(1000*float(summary["psd_point_gy"]), 2),
                "label": "Posición original" if number == 0 else f"Posición {number}",
                "time": time.strftime("%H:%M:%S")}

    def _save(self):
        (self.positions/HISTORY).write_text(json.dumps(self.history, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")

    def directory(self, number: int) -> Path:
        for entry in self.history:
            if entry["number"] == number:
                return Path(entry["directory"])
        raise KeyError(number)

    def recalculate(self, offset: dict) -> dict:
        from dermadose.caso import main as run_case
        from dermadose.geometria.reference_frames import manual_offset
        clean = {k: float(offset.get(k, 0.)) for k in OFFSET_KEYS}
        manual_offset({"manual_offset": clean})            # rangos válidos o InputError
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Ya hay un recálculo en curso.")
        try:
            number = max(h["number"] for h in self.history) + 1
            target = self.positions/(f"pos_{number:02d}_lat{clean['lateral_mm']:+g}_lon{clean['longitudinal_mm']:+g}"
                                     f"_giro{clean['rotation_deg']:+g}")
            argv = [str(self.folder)] + self.argv + [
                "--salida", str(target), "--sin-base", "--visor", "--rapido",
                "--desplazamiento-lateral-mm", str(clean["lateral_mm"]),
                "--desplazamiento-longitudinal-mm", str(clean["longitudinal_mm"]), "--giro-deg", str(clean["rotation_deg"])]
            started = time.perf_counter()
            if run_case(argv) != 0 or not (target/VIEWER).is_file():
                raise RuntimeError("El recálculo no terminó: revise los mensajes de la consola.")
            entry = self._entry(number, target, clean)
            entry["seconds"] = round(time.perf_counter() - started, 1)
            self.history.append(entry)
            self._save()
            return entry
        finally:
            self.lock.release()

    def report(self, number: int) -> Path:
        """Informe PDF de una posición; las posiciones de prueba lo generan la primera vez que se pide."""
        directory = self.directory(number)
        path = directory/"informe_dosimetrico.pdf"
        if not path.is_file():
            from dermadose.salida.informe_pdf import generar_informe
            config = _read_json(directory/"auditoria"/"configuracion_efectiva.json")
            with self.lock:
                path = Path(generar_informe(directory, rdsr=Path(self.audit["rdsr"]), equipo=config))
        return path

    def data(self, number: int) -> dict:
        """Datos del visor de una posición y estado del editor, para cambiar las dosis sin recargar."""
        directory = self.directory(number)
        html = (directory/VIEWER).read_text(encoding="utf-8")
        start = html.find('id="viewer-data"')
        start = html.find(">", start) + 1
        end = html.find("</script>", start)
        if start <= 0 or end < 0:
            raise KeyError(number)
        viewer = json.loads(html[start:end])
        return {"viewer": viewer,
                "state": {"current": number, "history": self.history, "outline": table_outline(directory)}}

    def page(self, number: int) -> bytes:
        directory = self.directory(number)
        html = (directory/VIEWER).read_text(encoding="utf-8")
        # El enlace del informe apunta al servidor, que lo sirve o lo genera si la posición no lo tiene.
        start = html.find('id="descargar-informe"')
        if start >= 0:
            tag_start = html.rfind("<a", 0, start)
            href = html.find('href="', tag_start)
            href_end = html.find('"', href + 6)
            if tag_start >= 0 and 0 <= href < html.find(">", start) and href_end > href:
                html = html[:href + 6] + f"/informe/{number}" + html[href_end:]
        state = {"current": number, "history": self.history, "outline": table_outline(directory)}
        panel = PANEL.replace("__STATE__", json.dumps(state, ensure_ascii=False).replace("<", "\\u003c"))
        index = html.rfind("</body>")
        return (html[:index] + panel + html[index:] if index >= 0 else html + panel).encode("utf-8")


def make_handler(session: Session):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # sin ruido en la consola
            pass

        def _send(self, status, body: bytes, kind="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, value):
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", ""):
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", "/visor/0")      # al abrir, siempre la posición original
                self.end_headers()
                return
            if path.startswith("/visor/"):
                try:
                    self._send(HTTPStatus.OK, session.page(int(path.rsplit("/", 1)[1])), "text/html; charset=utf-8")
                except (KeyError, ValueError, OSError):
                    self._json(HTTPStatus.NOT_FOUND, {"error": "Posición no encontrada."})
                return
            if path.startswith("/informe/"):
                try:
                    pdf = session.report(int(path.rsplit("/", 1)[1])).read_bytes()
                except (KeyError, ValueError, OSError) as exc:
                    self._json(HTTPStatus.NOT_FOUND, {"error": f"Informe no disponible: {exc}"})
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", 'attachment; filename="informe_dosimetrico.pdf"')
                self.send_header("Content-Length", str(len(pdf)))
                self.end_headers()
                self.wfile.write(pdf)
                return
            if path.startswith("/api/datos/"):
                try:
                    self._json(HTTPStatus.OK, session.data(int(path.rsplit("/", 1)[1])))
                except (KeyError, ValueError, OSError):
                    self._json(HTTPStatus.NOT_FOUND, {"error": "Posición no encontrada."})
                return
            if path == "/api/historial":
                self._json(HTTPStatus.OK, session.history)
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "No encontrado."})

        def do_POST(self):
            if self.path != "/api/recalcular":
                self._json(HTTPStatus.NOT_FOUND, {"error": "No encontrado."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                offset = json.loads(self.rfile.read(length) or b"{}")
                self._json(HTTPStatus.OK, session.recalculate(offset))
            except RuntimeError as exc:
                self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
            except (ValueError, TypeError, KeyError, OSError) as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return Handler


def serve(folder: Path, results: Path, base_argv: list[str], *, port: int = 0, open_browser: bool = True):
    """Sirve el visor con recálculo hasta Ctrl+C. Solo escucha en este ordenador (127.0.0.1)."""
    session = Session(folder, results, base_argv)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(session))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"\nVisor interactivo en {url}  (Ctrl+C para terminar)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nVisor interactivo cerrado.")
    finally:
        server.server_close()
    return 0


PANEL = (Path(__file__).parent/"data"/"visor_edicion.html").read_text(encoding="utf-8")
