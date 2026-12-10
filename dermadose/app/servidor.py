"""Servidor HTTP de la aplicación local."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from importlib.util import find_spec
import json
import logging
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from dermadose import __version__
from .config_app import Preferences, browse

ASSETS = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}
LOG = logging.getLogger(__name__)


class AppServer(ThreadingHTTPServer):
    def __init__(self, port=8765, preferences=None, folder=None, parallel=None):
        self.preferences = preferences or Preferences()
        self.overrides = {}
        self.lock = Lock()
        if folder is not None:
            from .config_app import select_folder
            self.overrides["carpeta_casos"] = str(select_folder(folder))
        if parallel is not None:
            self.overrides["paralelo"] = parallel
        super().__init__(("127.0.0.1", port), Handler)

    def effective_preferences(self):
        return {**self.preferences.read(), **self.overrides}

    def save_preferences(self, changes):
        with self.lock:
            data = self.preferences.update(changes)
            self.overrides = {key: value for key, value in self.overrides.items() if key not in changes}
            return {**data, **self.overrides}


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if code != "-" and int(code) >= 400:
            LOG.warning("HTTP %s %s", code, self.command)

    def send_payload(self, data, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, data, status=200):
        self.send_payload(json.dumps(data, ensure_ascii=False).encode(), "application/json", status)

    def error(self, status, code, message):
        self.send_json({"error": {"codigo": code, "mensaje": message}}, status)

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Envíe las preferencias en JSON.")
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length <= 65536:
            raise ValueError("El tamaño de la petición de preferencias es inválido.")
        return json.loads(self.rfile.read(length))

    def dispatch(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get_all("Host", []) not in ([host] for host in hosts):
            return self.error(403, "host_no_permitido", "La aplicación solo acepta conexiones locales.")
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if self.headers.get("X-DermaDose") != "1" or (origin and origin not in {f"http://{h}" for h in hosts}):
                return self.error(403, "peticion_no_permitida", "Petición de modificación sin autorización local.")
        try:
            url = urlsplit(self.path)
            if self.command == "GET":
                if url.path in ASSETS:
                    name, mime = ASSETS[url.path]
                    return self.send_payload(files("dermadose.app").joinpath("web", name).read_bytes(), mime)
                if url.path == "/api/estado":
                    return self.send_json({
                        "aplicacion": "dermadose-app", "version": __version__,
                        "carpeta_casos": self.server.effective_preferences()["carpeta_casos"],
                        "spekpy": find_spec("spekpy") is not None, "trabajos_activos": [],
                    })
                if url.path == "/api/preferencias":
                    return self.send_json(self.server.effective_preferences())
                if url.path == "/api/sistema/carpetas":
                    return self.send_json(browse(parse_qs(url.query).get("ruta", [""])[0]))
            if self.command == "PUT" and url.path == "/api/preferencias":
                return self.send_json(self.server.save_preferences(self.read_json()))
            self.error(404, "ruta_desconocida", "Ruta no disponible.")
        except FileNotFoundError as exc:
            self.error(404, "ruta_inexistente", f"No se encuentra la ruta solicitada. {exc.filename or ''}")
        except PermissionError as exc:
            self.error(403, "sin_acceso", str(exc))
        except (ValueError, RuntimeError) as exc:
            self.error(400, "entrada_invalida", str(exc))
        except OSError:
            LOG.exception("Error del sistema al atender la petición")
            self.error(500, "error_del_sistema", "No se pudo completar la operación en disco.")

    do_GET = do_PUT = do_POST = do_DELETE = dispatch
