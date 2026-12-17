"""Servidor HTTP de la aplicación local."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from importlib.util import find_spec
import json
import logging
import os
import socket
import sqlite3
from threading import Lock
from urllib.parse import parse_qs, unquote, urlsplit

from dermadose import __version__
from .config_app import Preferences, browse
from .servicios import casos, resultados, perfiles, esquema_perfil, salas
from .servicios.interactivo import Sessions
from .trabajos import ACTIVE, JobConflict, Jobs

ASSETS = {"/geometria-referencia.png": ("geometria-referencia.png", "image/png"),
          "/salas.js": ("salas.js", "text/javascript"), "/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/casos.js": ("casos.js", "text/javascript"),
          "/resultados.js": ("resultados.js", "text/javascript"), "/perfiles.js": ("perfiles.js", "text/javascript")}
LOG = logging.getLogger(__name__)


class AppServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, port=8765, preferences=None, folder=None, parallel=None):
        self.jobs = Jobs()
        self.sessions = Sessions()
        self.rooms_busy = False
        self.rooms = None
        self.preferences = preferences or Preferences()
        self.overrides = {}
        self.lock = Lock()
        if folder is not None:
            from .config_app import select_folder
            self.overrides["carpeta_casos"] = str(select_folder(folder))
        if parallel is not None:
            self.overrides["paralelo"] = parallel
        super().__init__(("127.0.0.1", port), Handler)
        self.rooms = salas.Rooms(self)
        try:
            self.rooms.activate(casos.rooms_root())      # carpeta fija de salas, siempre activa
        except JobConflict:
            self.rooms_busy = True
        except (OSError, sqlite3.Error):
            LOG.exception("No se pudo recuperar el registro de salas.")

    def server_close(self):
        if self.rooms:
            self.rooms.stop()
        self.jobs.close()
        if self.rooms:
            self.rooms.join()
        super().server_close()

    def effective_preferences(self):
        return {**self.preferences.read(), **self.overrides}

    def save_preferences(self, changes):
        with self.lock:
            data = self.preferences.update(changes)
            self.overrides = {key: value for key, value in self.overrides.items() if key not in changes}
        if "paralelo" in changes and self.rooms:
            self.rooms.wake.set()               # la cola de salas ajusta sus hilos
        return {**data, **self.overrides}


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if code != "-" and int(code) >= 400:
            LOG.warning("HTTP %s %s", code, self.command)

    def send_payload(self, data, mime, status=200, *, attachment=None, viewer=False, embedded=False, interactive=False):
        self.send_response(status)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") or mime == "application/json" else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        policy = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        if viewer:
            policy = ("sandbox allow-scripts allow-downloads; default-src 'none'; script-src 'unsafe-inline'; "
                      "style-src 'unsafe-inline'; img-src data: blob:; worker-src blob:; "
                      "frame-ancestors 'none'; base-uri 'none'")
        if embedded:
            policy = policy.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        if interactive:
            policy = policy.replace("sandbox allow-scripts allow-downloads;", "sandbox allow-scripts allow-downloads allow-same-origin;")
            policy += "; connect-src 'self'"
        self.send_header("Content-Security-Policy", policy)
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, data, status=200):
        self.send_payload(json.dumps(data, ensure_ascii=False).encode(), "application/json", status)

    def error(self, status, code, message):
        self.send_json({"error": {"codigo": code, "mensaje": message}}, status)

    def reject_request(self, code, message):
        self.error(403, code, message)
        # Windows puede descartar la respuesta si se cierra con datos pendientes.
        length = self.headers.get("Content-Length", "")
        if length.isascii() and length.isdecimal() and len(length) <= 5 and int(length) <= 65536:
            self.connection.settimeout(0.5)
            try:
                self.rfile.read(int(length))
            except OSError:
                pass

    def read_json(self, limit=65536):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Envíe las preferencias en JSON.")
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= limit:
            raise ValueError("El tamaño de la petición de preferencias es inválido.")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("Envíe un objeto JSON.")
        return data

    def dispatch(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get_all("Host", []) not in ([host] for host in hosts):
            return self.reject_request("host_no_permitido", "La aplicación solo acepta conexiones locales.")
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if self.headers.get("X-DermaDose") != "1" or (origin and origin not in {f"http://{h}" for h in hosts}):
                return self.reject_request("peticion_no_permitida", "Petición de modificación sin autorización local.")
        try:
            url = urlsplit(self.path)
            if self.command == "POST" and url.path == "/api/sistema/seleccionar-carpetas":
                from .selector_nativo import choose_folders
                return self.send_json(choose_folders(self.read_json().get("ruta", "")))
            if self.command == "POST" and url.path == "/api/sistema/seleccionar-carpeta":
                from .selector_nativo import choose_folder
                return self.send_json(choose_folder(self.read_json().get("ruta", "")))
            if self.command == "GET":
                if url.path == "/favicon.ico":
                    return self.send_payload(b"", "image/x-icon", status=204)
                if url.path in ASSETS:
                    name, mime = ASSETS[url.path]
                    return self.send_payload(files("dermadose.app").joinpath("web", name).read_bytes(), mime)
                if url.path == "/api/estado":
                    return self.send_json({
                        "aplicacion": "dermadose-app", "version": __version__,
                        "revision": getattr(self.server, "revision", None),
                        "carpeta_casos": self.server.effective_preferences()["carpeta_casos"],
                        "spekpy": find_spec("spekpy") is not None,
                        "trabajos_activos": [j for j in self.server.jobs.list() if j["estado"] in ACTIVE],
                    })
                if url.path == "/api/casos/perfiles":
                    root = self.server.effective_preferences()["carpeta_casos"]
                    offered = casos.offered_profiles(root)
                    if parse_qs(url.query).get("detalles") == ["1"]:
                        hidden = perfiles.read_hidden(root) if root else set()
                        choices = []
                        for key, path in offered.items():
                            if "distribuido/" + key in hidden:
                                continue
                            try:
                                name = casos.read_object(path).get("device", {}).get("name") or path.stem
                            except (OSError, ValueError, AttributeError):
                                name = path.stem
                            choices.append({"id": key, "nombre": name})
                        return self.send_json(choices)
                    return self.send_json(list(offered))
                if url.path == "/api/preferencias":
                    return self.send_json(self.server.effective_preferences())
                if url.path == "/api/sistema/carpetas":
                    return self.send_json(browse(parse_qs(url.query).get("ruta", [""])[0]))
            if self.command == "PUT" and url.path == "/api/preferencias":
                return self.send_json(self.server.save_preferences(self.read_json()))
            segments = url.path.strip("/").split("/")
            if segments[:2] == ["api", "perfiles"]:
                root = self.server.effective_preferences()["carpeta_casos"]
                if root is None:
                    raise ValueError("Seleccione primero una carpeta de casos para su biblioteca de perfiles.")
                if self.command == "GET" and segments[2:] == ["comparar"]:
                    query = parse_qs(url.query)
                    return self.send_json(perfiles.compare(root, query.get("a", [None])[0], query.get("b", [None])[0]))
                if self.command == "GET" and segments[2:] == ["esquema"]:
                    return self.send_json(esquema_perfil.schema())
                if self.command == "POST" and segments[2:] == ["validar"]:
                    data = self.read_json(1048576)
                    base = perfiles.path_for(root, data["id"]).parent if data.get("id") else perfiles.library(root)
                    return self.send_json(perfiles.validate(data.get("datos"), base))
                if len(segments) == 2:
                    if self.command == "GET":
                        return self.send_json(perfiles.list_profiles(root))
                    if self.command == "POST":
                        return self.send_json(perfiles.create(root, self.read_json(1048576)), 201)
                if len(segments) >= 3:
                    identifier = unquote(segments[2])
                    if len(segments) == 3:
                        if self.command == "GET":
                            return self.send_json(perfiles.read(root, identifier))
                        if self.command == "PUT":
                            data = self.read_json(1048576)
                            saved = perfiles.save(root, identifier, data.get("datos"), data.get("modificado_al_abrir"))
                            # Las salas que usan este perfil pasan a su versión nueva; la página ofrece recalcular.
                            key = identifier.split("/", 1)[1] if identifier.startswith("distribuido/") else identifier
                            rooms_root = casos.rooms_root()
                            self.server.rooms.activate(rooms_root)
                            return self.send_json({**saved, "salas_actualizadas": self.server.rooms.refresh_profile(rooms_root, key)})
                        if self.command == "DELETE":
                            data = self.read_json()
                            perfiles.trash(root, identifier, data.get("modificado_al_abrir"))
                            return self.send_json({})
                    if len(segments) == 4 and segments[3] == "caracterizar" and self.command == "POST":
                        source, target = perfiles.characterization_request(root, identifier, self.read_json())
                        job = self.server.jobs.add(target.parent, self.server.effective_preferences()["paralelo"], kind="caracterizar", options=(str(source),), destination=target)
                        return self.send_json({"trabajo": job}, 202)
                    if self.command == "POST" and segments[2:] == ["restaurar-ocultos"]:
                        perfiles.restore_hidden(root)
                        return self.send_json({})
                    if self.command == "POST" and len(segments) == 4 and segments[3] == "ocultar":
                        perfiles.hide(root, identifier, self.read_json().get("modificado_al_abrir"))
                        return self.send_json({})
                    if self.command == "POST" and len(segments) == 4 and segments[3] == "guardar-copia":
                        data = self.read_json(1048576)
                        return self.send_json(perfiles.save_distributed_copy(
                            root, identifier, data.get("datos"), data.get("modificado_al_abrir"), data.get("nombre")), 201)
                    if len(segments) == 4 and segments[3] == "renombrar" and self.command == "POST":
                        data = self.read_json()
                        return self.send_json(perfiles.rename(root, identifier, data.get("nombre"), data.get("modificado_al_abrir")))
                    if len(segments) == 4 and segments[3] == "descargar" and self.command == "GET":
                        path = perfiles.path_for(root, identifier)
                        return self.send_payload(path.read_bytes(), "application/json", attachment="perfil_equipo.json")
            if self.command == "GET" and url.path == "/plotly.min.js":
                library = files("plotly").joinpath("package_data", "plotly.min.js")
                return self.send_payload(library.read_bytes(), "text/javascript")
            if segments[:2] == ["api", "resultados"] or url.path == "/api/resultados.csv" or segments[0] == "caso":
                preferences = self.server.effective_preferences()
                root = preferences["carpeta_casos"]
                if root is None:
                    raise ValueError("Seleccione primero una carpeta de casos.")
                query = {key: values[0] for key, values in parse_qs(url.query).items()}
                if self.command == "POST" and url.path in {"/api/resultados", "/api/resultados.csv"}:
                    query["buscar"] = self.read_json().get("buscar", "")
                    if url.path == "/api/resultados":
                        return self.send_json(resultados.list_results(root, query))
                    return self.send_payload(resultados.export_csv(root, query), "text/csv",
                                             attachment="dermadose_casos.csv")
                if self.command == "GET":
                    if url.path == "/api/resultados":
                        return self.send_json(resultados.list_results(root, query))
                    if url.path == "/api/resultados.csv":
                        table = query.pop("tabla", "casos")
                        payload = resultados.export_csv(root, query, table)
                        return self.send_payload(payload, "text/csv", attachment=f"dermadose_{table}.csv")
                    if segments[0] == "caso" and len(segments) in (3, 4):
                        name = segments[-1]
                        if (len(segments) == 3 and name in {"informe.pdf", "visor"} or
                                len(segments) == 4 and segments[2] == "figuras" and name.endswith(".png")):
                            path, mime = resultados.artifact(root, unquote(segments[1]), name)
                            if name == "visor":
                                return self.send_payload(resultados.viewer_page(path, unquote(segments[1])), mime,
                                                         viewer=True, embedded=True)
                            download = name == "informe.pdf" and query.get("descargar") == "1"
                            return self.send_payload(path.read_bytes(), mime, embedded=True,
                                                     attachment="informe_dosimetrico.pdf" if download else None)
                        if len(segments) == 3 and name == "informe-acumulado.html":
                            from .servicios.informe_acumulado import render
                            case_id = unquote(segments[1])
                            data = resultados.accumulation(root, case_id)
                            return self.send_payload(render(data, case_id), "text/html; charset=utf-8", embedded=True)
                        if len(segments) == 3 and name == "acumulado.png":
                            path = resultados.accumulation_file(root, unquote(segments[1]), "mapa_acumulado.png")
                            return self.send_payload(path.read_bytes(), "image/png")
                    if segments[:2] == ["api", "resultados"] and len(segments) >= 3:
                        case_id = unquote(segments[2])
                        if len(segments) == 3:
                            return self.send_json(resultados.detail(root, case_id))
                        if len(segments) == 4 and segments[3] in {"hda", "eventos"}:
                            return self.send_json(resultados.result_rows(root, case_id, segments[3]))
                        if len(segments) == 4 and segments[3] == "acumulado":
                            return self.send_json(resultados.accumulation(root, case_id))
                        if len(segments) == 5 and segments[3] == "auditoria":
                            return self.send_json(resultados.audit(root, case_id, unquote(segments[4])))
                if self.command == "POST" and segments == ["api", "resultados", "comparar"]:
                    return self.send_json(resultados.compare_cases(root, self.read_json().get("ids")))
                if self.command == "POST" and len(segments) == 4 and segments[:2] == ["api", "resultados"]:
                    case_id = unquote(segments[2])
                    if segments[3] == "acumulado":
                        options = resultados.accumulation_options(root, case_id, self.read_json())
                        folder = casos.resolve_case(root, case_id)
                        job = self.server.jobs.add(folder, preferences["paralelo"], kind="acumulado", options=options)
                        return self.send_json({"trabajo": job}, 202)
                    if segments[3] == "interactivo":
                        session = self.server.sessions.get(root, case_id, self.server.jobs, preferences["paralelo"])
                        return self.send_json({"url": session.prefix + "/visor/0"})
                    if segments[3] == "visor":
                        folder = casos.resolve_case(root, case_id)
                        saved = casos.read_object(casos.case_file(folder, "_dermadose_app.json"))
                        options = casos.option_args({**saved, "visor": True})
                        job = self.server.jobs.add(folder, preferences["paralelo"], options=options)
                        return self.send_json({"trabajo": job}, 202)
                if segments[0] == "caso" and len(segments) >= 4 and segments[2] == "interactivo":
                    session = self.server.sessions.get(root, unquote(segments[1]), self.server.jobs, preferences["paralelo"])
                    route = segments[3:]
                    if self.command == "GET":
                        if len(route) == 2 and route[0] in {"visor", "informe"}:
                            number = int(route[1])
                            if route[0] == "visor":
                                return self.send_payload(session.page(number), "text/html", viewer=True,
                                                         embedded=True, interactive=True)
                            return self.send_payload(session.report(number).read_bytes(), "application/pdf", embedded=True,
                                                     attachment="informe_dosimetrico.pdf")
                        if len(route) == 3 and route[:2] == ["api", "datos"]:
                            return self.send_json(session.data(int(route[2])))
                        if route == ["api", "historial"]:
                            return self.send_json(resultados.positions(root, unquote(segments[1])))
                    if self.command == "POST" and route == ["api", "recalcular"]:
                        return self.send_json(session.recalculate(self.read_json()))
                if self.command == "POST" and len(segments) == 4 and segments[:2] == ["api", "resultados"] and segments[3] == "informe":
                    folder = resultados.results_folder(root, unquote(segments[2])).parent
                    job = self.server.jobs.add(folder, preferences["paralelo"], kind="informe")
                    return self.send_json({"trabajo": job}, 202)
            if self.command == "POST" and url.path == "/api/base/reconstruir":
                preferences = self.server.effective_preferences()
                if not preferences["carpeta_casos"]:
                    raise ValueError("Seleccione primero una carpeta de casos.")
                root = resultados.database_path(preferences["carpeta_casos"]).parent
                return self.send_json({"trabajo": self.server.jobs.add(root, preferences["paralelo"], kind="reconstruir_base")}, 202)
            if segments[:2] == ["api", "salas"]:
                # Las salas no dependen de la carpeta de casos: viven en la carpeta fija DermaDose/salas.
                root = casos.rooms_root()
                rooms = self.server.rooms
                rooms.activate(root)
                if len(segments) == 2:
                    if self.command == "GET":
                        return self.send_json(rooms.list(root))
                    if self.command == "POST":
                        return self.send_json(rooms.save(root, self.read_json()), 201)
                if len(segments) >= 3:
                    identifier = segments[2]
                    if len(segments) == 3:
                        if self.command in {"GET", "POST"}:
                            search = self.read_json().get("buscar", "") if self.command == "POST" else ""
                            query = parse_qs(url.query)
                            page = int(query.get("pagina", ["1"])[0])
                            if not 1 <= page <= 1_000_000:
                                raise ValueError("Página fuera de rango.")
                            return self.send_json(rooms.detail(root, identifier, page, query.get("estado", [""])[0],
                                                               query.get("desde", [""])[0], query.get("hasta", [""])[0], search))
                        if self.command == "PUT":
                            return self.send_json(rooms.save(root, self.read_json(), identifier))
                        if self.command == "DELETE":
                            data = self.read_json()
                            if data.get("completa"):
                                return self.send_json(rooms.delete_room(root, identifier, data.get("nombre")))
                            return self.send_json(rooms.set_state(root, identifier, "eliminar"))
                    if self.command == "POST" and len(segments) == 4:
                        action = segments[3]
                        if action == "calcular-todos":
                            return self.send_json(rooms.calculate_new(root, identifier), 202)
                        if action == "eliminar-procedimientos":
                            return self.send_json(rooms.remove_procedures(root, identifier, self.read_json().get("ids")))
                        if action == "vista-previa":
                            # Hasta 20 000 rutas de carpetas: la petición puede pasar de los 64 KB habituales.
                            return self.send_json(rooms.preview(root, identifier, self.read_json(limit=8 * 1024 * 1024)))
                        if action == "importar":
                            data = self.read_json()
                            calculate = data.get("calcular", False)
                            if type(calculate) is not bool:
                                raise ValueError("La opción calcular debe ser una casilla.")
                            return self.send_json(rooms.enqueue(root, identifier, data.get("token"), calculate=calculate), 202)
                        if action == "aviso-perfil-visto":
                            return self.send_json(rooms.dismiss_profile_notice(root, identifier))
                        if action == "comprobar-perfil":
                            return self.send_json({"salas_actualizadas": rooms.refresh_profiles(root, identifier)})
                        if action == "recalcular-desactualizados":
                            return self.send_json(rooms.recalculate_outdated(root, identifier), 202)
                        if action in {"pausar", "reanudar", "reactivar", "cancelar-pendientes"}:
                            return self.send_json(rooms.set_state(root, identifier, action))
                    if self.command == "POST" and len(segments) == 5:
                        if segments[4] == "calcular":
                            return self.send_json(rooms.calculate_one(root, identifier, segments[3]), 202)
                        if segments[4] == "reintentar":
                            rooms.retry(root, identifier, segments[3])
                            return self.send_json({}, 202)
                        if segments[4] == "cancelar":
                            rooms.cancel(root, identifier, segments[3])
                            return self.send_json({})
            if segments[:2] == ["api", "casos"]:
                preferences = self.server.effective_preferences()
                root = preferences["carpeta_casos"]
                if root is None:
                    raise ValueError("Seleccione primero una carpeta de casos.")
                if self.command == "POST" and segments == ["api", "casos", "buscar"]:
                    return self.send_json(casos.list_cases(root, self.read_json().get("buscar", "")))
                if len(segments) == 2:
                    if self.command == "GET":
                        return self.send_json(casos.list_cases(root))
                    if self.command == "POST":
                        data = self.read_json(32 * 1024 * 1024)
                        with self.server.lock:
                            return self.send_json(casos.create_case(root, data), 201)
                if self.command == "POST" and segments[2:] == ["calcular-lote"]:
                    ids = self.read_json().get("ids")
                    if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or any(not isinstance(value, str) for value in ids) or len(set(ids)) != len(ids):
                        raise ValueError("Seleccione entre 1 y 50 casos distintos.")
                    with self.server.lock:
                        batch = []
                        for identifier in ids:
                            folder = casos.resolve_case(root, identifier)
                            if (folder / salas.MARKER).is_file():
                                raise JobConflict("Gestiona este procedimiento desde Salas.")
                            row = casos.inspect_case(folder)
                            if row["estado"] == "incompleto":
                                return self.error(422, "caso_incompleto", identifier + ": " + row["motivo"] + " No se ha encolado ningún caso.")
                            saved = casos.read_object(casos.case_file(folder, "_dermadose_app.json"))
                            batch.append((folder, tuple(casos.option_args(saved))))
                        jobs = self.server.jobs.add_batch(batch, preferences["paralelo"])
                    return self.send_json({"trabajos": jobs}, 202)
                if self.command == "POST" and segments[2:] == ["resumir-rdsr"]:
                    return self.send_json(casos.rdsr_summary(casos.decode_report(
                        self.read_json(32 * 1024 * 1024).get("rdsr"))))
                if len(segments) >= 3:
                    folder = casos.resolve_case(root, unquote(segments[2]))
                    if self.command != "GET" and (folder / salas.MARKER).is_file():
                        raise JobConflict("Gestiona este procedimiento desde Salas.")
                    if self.command == "GET" and len(segments) == 3:
                        return self.send_json(casos.detail(folder))
                    if len(segments) == 4:
                        action = segments[3]
                        if self.command == "POST" and action in {"calcular", "comprobar"}:
                            with self.server.lock:
                                row = casos.inspect_case(folder)
                                if row["estado"] == "incompleto":
                                    return self.error(422, "caso_incompleto", row["motivo"])
                                saved = casos.read_object(casos.case_file(folder, "_dermadose_app.json"))
                                options = casos.option_args(saved)
                                job = self.server.jobs.add(folder, preferences["paralelo"], kind=action, options=options)
                            return self.send_json({"trabajo": job}, 202)
                        if (self.command, action) in {("PUT", "datos"), ("PUT", "opciones"), ("PUT", "mesa"), ("POST", "ficheros")}:
                            data = self.read_json(32 * 1024 * 1024 if action == "ficheros" else 65536)
                            with self.server.lock:
                                if any(job["caso"] == folder.name and job["estado"] in ACTIVE for job in self.server.jobs.list()):
                                    raise JobConflict("Espere a que termine el cálculo para editar el caso.")
                                if action == "ficheros":
                                    result = casos.replace_input(folder, data)
                                elif action == "mesa":
                                    result = casos.save_table(folder, data)
                                elif action == "datos":
                                    path = casos.case_file(folder, "datos_informe.json")
                                    previous = casos.read_object(path)
                                    casos.write_object(path, {**{k: v for k, v in previous.items() if k not in casos.REPORT_FIELDS or
                                                               (k in {"region", "medico", "sala", "centro"} and k not in data)},
                                                              **casos.report_values(data)})
                                    result = casos.detail(folder)
                                else:
                                    casos.option_args(data)
                                    casos.write_object(casos.case_file(folder, "_dermadose_app.json"), data)
                                    result = data
                            return self.send_json(result)
            if segments[:2] == ["api", "trabajos"]:
                jobs = self.server.jobs
                if self.command == "GET" and len(segments) == 2:
                    return self.send_json(jobs.list())
                if self.command == "GET" and len(segments) == 3:
                    return self.send_json(jobs.get(segments[2]))
                if self.command == "GET" and len(segments) == 4 and segments[3] == "log":
                    start = int(parse_qs(url.query).get("desde", ["0"])[0])
                    if start < 0:
                        raise ValueError("La línea inicial debe ser positiva o cero.")
                    return self.send_json(jobs.log(segments[2], start))
                if self.command == "POST" and len(segments) == 4 and segments[3] == "cancelar":
                    return self.send_json(jobs.cancel(segments[2]))
            self.error(404, "ruta_desconocida", "Ruta no disponible.")
        except perfiles.ProfileInvalid as exc:
            first = exc.report["errores"][0]
            return self.send_json({"error": {"codigo": "perfil_invalido", "mensaje": first["mensaje"], "campo": first.get("campo")},
                                   "validacion": exc.report}, 422)
        except (JobConflict, perfiles.ProfileConflict) as exc:
            self.error(409, "trabajo_activo", str(exc))
        except FileNotFoundError as exc:
            self.error(404, "ruta_inexistente", f"No se encuentra la ruta solicitada. {exc.filename or str(exc)}")
        except PermissionError as exc:
            self.error(403, "sin_acceso", str(exc))
        except (ValueError, RuntimeError, TypeError) as exc:
            self.error(400, "entrada_invalida", str(exc))
        except (OSError, sqlite3.Error):
            LOG.exception("Error del sistema al atender la petición")
            self.error(500, "error_del_sistema", "No se pudo completar la operación en disco.")

    do_GET = do_PUT = do_POST = do_DELETE = dispatch
