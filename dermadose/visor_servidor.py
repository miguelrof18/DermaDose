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
    """Tablero y colchoneta en las coordenadas de la malla del visor (TC/LPS), para dibujarlos."""
    from dermadose.geometria.reference_frames import ct_to_table
    config = _read_json(results/"auditoria"/"configuracion_efectiva.json")
    registration = config.get("patient", {}).get("ct_registration")
    table = config.get("geometry", {}).get("table_calibration", {})
    if not registration or "anchor_table_mm" not in registration or not table.get("length_mm"):
        return None
    transform, _ = ct_to_table(registration)
    inverse = np.linalg.inv(transform)
    length, width = float(table["length_mm"]), float(table.get("width_mm", 500.))
    thickness = float(table.get("thickness_mm", 30.))
    mattress = max(0., -float(registration["anchor_table_mm"][1]))

    def box(y_top, y_bottom):
        corners = [(x, y, z) for y in (y_top, y_bottom) for z in (0., -length) for x in (-width/2, width/2)]
        points = np.c_[np.asarray(corners), np.ones(8)] @ inverse.T
        return np.round(points[:, :3], 2).tolist()

    return {"table": box(0., thickness), "mattress": box(-mattress, 0.) if mattress > 0 else None,
            "mattress_mm": mattress}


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
        base_offset = self.audit.get("placement", {}).get("manual_offset") or {}
        if not self.history or self.history[0].get("directory") != str(self.results):
            self.history = [self._entry(0, self.results, {k: float(base_offset.get(k, 0.)) for k in OFFSET_KEYS})] + [
                h for h in self.history if h.get("number", 0) > 0 and Path(h["directory"]).is_dir()]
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
                "--salida", str(target), "--sin-base", "--visor",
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

    def page(self, number: int) -> bytes:
        directory = self.directory(number)
        html = (directory/VIEWER).read_text(encoding="utf-8")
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
                self.send_header("Location", f"/visor/{session.history[-1]['number']}")
                self.end_headers()
                return
            if path.startswith("/visor/"):
                try:
                    self._send(HTTPStatus.OK, session.page(int(path.rsplit("/", 1)[1])), "text/html; charset=utf-8")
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


PANEL = r"""
<style>
  #pos-panel { position: fixed; right: 14px; top: 76px; width: 300px; max-height: calc(100vh - 96px); overflow: auto;
    background: #182334ee; border: 1px solid #44597a; border-radius: 10px; padding: 12px 14px; z-index: 50;
    font: 13px system-ui, -apple-system, Segoe UI, sans-serif; color: #e7edf7; box-shadow: 0 6px 24px #0008; }
  #pos-panel h2 { margin: 0 0 8px; font-size: 14px; }
  #pos-panel label { display: block; margin-top: 8px; font-size: 12px; color: #c9d5e4; }
  #pos-panel .row { display: flex; gap: 6px; align-items: center; }
  #pos-panel input[type=range] { flex: 1; accent-color: #77afea; }
  #pos-panel input[type=number] { width: 74px; padding: 4px; border: 1px solid #53657b; border-radius: 6px; background: #111d2e; color: #e7edf7; }
  #pos-panel button { margin-top: 10px; width: 100%; padding: 9px; border: 1px solid #6f8db3; border-radius: 7px; background: #2f5a8c; color: #fff; font-weight: 600; cursor: pointer; }
  #pos-panel button:disabled { background: #3a4656; cursor: wait; }
  #pos-panel table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12px; }
  #pos-panel td, #pos-panel th { padding: 3px 4px; border-bottom: 1px solid #33435a; text-align: right; }
  #pos-panel td:first-child, #pos-panel th:first-child { text-align: left; }
  #pos-panel tr.current td { color: #ffd488; font-weight: 600; }
  #pos-panel a { color: #8cc4ff; }
  #pos-status { margin-top: 8px; font-size: 12px; color: #f3d894; min-height: 1.2em; }
  #pos-panel .hint { font-size: 11px; color: #9fb0c6; margin: 6px 0 0; }
  #pos-toggle { position: fixed; right: 14px; top: 40px; z-index: 51; padding: 5px 10px; border-radius: 6px;
    border: 1px solid #6f8db3; background: #243249; color: #f2f6fb; font: 12px system-ui, sans-serif; cursor: pointer; }
</style>
<button id="pos-toggle" type="button">Posición sobre el tablero</button>
<div id="pos-panel">
  <h2>Posición sobre el tablero</h2>
  <div id="pos-controls"></div>
  <button id="pos-run" type="button">Recalcular</button>
  <div id="pos-status"></div>
  <p class="hint">Lateral: + hacia la izquierda del tablero. Longitudinal: + hacia la cabecera. Giro alrededor del eje
    vertical: + lleva la cabeza hacia la izquierda del tablero. La altura no cambia: el paciente sigue apoyado en la
    colchoneta. El tablero se dibuja en gris y la colchoneta en azul.</p>
  <table><thead><tr><th>Posición</th><th>Lat.</th><th>Long.</th><th>Giro</th><th>PSD (mGy)</th></tr></thead><tbody id="pos-history"></tbody></table>
</div>
<script>
(function () {
  const S = __STATE__;
  const entry = S.history.find(h => h.number === S.current) || S.history[0];
  const fields = [["lateral_mm", "Lateral (mm)", 300, 5], ["longitudinal_mm", "Longitudinal (mm)", 300, 5],
                  ["rotation_deg", "Giro (°)", 30, 1]];
  const controls = document.getElementById("pos-controls");
  for (const [key, label, limit, step] of fields) {
    const value = entry.offset[key] || 0;
    controls.insertAdjacentHTML("beforeend", `<label for="pos-${key}">${label}</label><div class="row">
      <input type="range" id="pos-${key}-r" min="${-limit}" max="${limit}" step="${step}" value="${value}">
      <input type="number" id="pos-${key}" min="${-limit}" max="${limit}" step="${step}" value="${value}"></div>`);
    const range = document.getElementById(`pos-${key}-r`), box = document.getElementById(`pos-${key}`);
    range.addEventListener("input", () => { box.value = range.value; });
    box.addEventListener("input", () => { range.value = box.value; });
  }
  const body = document.getElementById("pos-history");
  for (const h of S.history) {
    const o = h.offset, sign = v => (v > 0 ? "+" : "") + Number(v).toFixed(0);
    body.insertAdjacentHTML("beforeend", `<tr class="${h.number === S.current ? "current" : ""}">
      <td><a href="/visor/${h.number}">${h.label}</a></td><td>${sign(o.lateral_mm)}</td><td>${sign(o.longitudinal_mm)}</td>
      <td>${sign(o.rotation_deg)}</td><td>${h.psd_mgy.toFixed(1)}</td></tr>`);
  }
  const status = document.getElementById("pos-status"), run = document.getElementById("pos-run");
  status.textContent = `Viendo: ${entry.label} · PSD ${entry.psd_mgy.toFixed(1)} mGy`;
  run.addEventListener("click", async () => {
    const offset = Object.fromEntries(fields.map(([key]) => [key, Number(document.getElementById(`pos-${key}`).value) || 0]));
    run.disabled = true; let seconds = 0;
    status.textContent = "Recalculando…";
    const timer = setInterval(() => { seconds += 1; status.textContent = `Recalculando… ${seconds} s`; }, 1000);
    try {
      const reply = await fetch("/api/recalcular", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(offset)});
      const result = await reply.json();
      if (!reply.ok) throw new Error(result.error || reply.statusText);
      location.href = `/visor/${result.number}`;
    } catch (error) {
      status.textContent = "Error: " + error.message;
      run.disabled = false;
    } finally { clearInterval(timer); }
  });
  const panel = document.getElementById("pos-panel");
  document.getElementById("pos-toggle").addEventListener("click", () => { panel.hidden = !panel.hidden; });
  // Tablero y colchoneta, y la cámara conservada entre posiciones.
  const ready = () => new Promise(resolve => { const t = setInterval(() => { if (window.doseViewerReady) { clearInterval(t); resolve(); } }, 200); });
  ready().then(() => {
    const graph = document.getElementById("dose-map");
    const traces = [];
    const box = (corners, color, name, opacity) => ({type: "mesh3d", x: corners.map(p => p[0]), y: corners.map(p => p[1]),
      z: corners.map(p => p[2]), i: [0,0,4,4,0,0,2,2,0,0,1,1], j: [1,2,5,6,1,4,3,6,2,4,3,5], k: [3,3,7,7,5,5,7,7,6,6,7,7],
      color: color, opacity: opacity, flatshading: true, hoverinfo: "name", name: name, showscale: false});
    if (S.outline) {
      traces.push(box(S.outline.table, "#9aa6b8", "Tablero", 0.55));
      if (S.outline.mattress) traces.push(box(S.outline.mattress, "#5f8fd6", `Colchoneta (${S.outline.mattress_mm.toFixed(0)} mm bajo carga)`, 0.25));
    }
    const saved = sessionStorage.getItem("dermadose-camera");
    const after = traces.length ? Plotly.addTraces(graph, traces) : Promise.resolve();
    after.then(() => {
      if (saved) Plotly.relayout(graph, {"scene.camera": JSON.parse(saved)});
      graph.on("plotly_relayout", event => {
        const camera = event["scene.camera"] || (graph.layout.scene && graph.layout.scene.camera);
        if (camera) sessionStorage.setItem("dermadose-camera", JSON.stringify(camera));
      });
    });
  });
})();
</script>
"""
