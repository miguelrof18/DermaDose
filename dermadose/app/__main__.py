"""Arranque de la aplicación DermaDose."""

import argparse
import errno
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
import webbrowser

from .servidor import AppServer


def revision():
    """Identifica también cambios locales aunque no cambie la versión del paquete."""
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix in {".py", ".js", ".css", ".html"} and path.is_file():
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=8765)
    parser.add_argument("--carpeta", type=Path)
    parser.add_argument("--sin-navegador", action="store_true")
    parser.add_argument("--paralelo", type=int)
    args = parser.parse_args(argv)
    if not 0 <= args.puerto <= 65535 or (args.paralelo is not None and args.paralelo < 1):
        parser.error("Indique un puerto entre 0 y 65535 y un paralelismo positivo.")
    url = f"http://127.0.0.1:{args.puerto}/"
    current = revision()
    settings = dict(folder=str(args.carpeta.resolve()) if args.carpeta else None, parallel=args.paralelo)
    interactive = not args.sin_navegador and sys.stdin is not None and sys.stdin.isatty()
    waiting = None
    while True:
        try:
            server = AppServer(args.puerto, **settings)
        except ValueError as exc:
            parser.error(str(exc))
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE, 10048) and getattr(exc, "winerror", None) != 10013:
                parser.error(str(exc))
            try:
                with build_opener(ProxyHandler({})).open(url + "api/estado", timeout=2) as response:
                    state = json.load(response)
            except (OSError, ValueError):
                state = {}
            if not isinstance(state, dict) or state.get("aplicacion") != "dermadose-app":
                # Durante el cierre el servidor puede dejar de responder antes de liberar el puerto.
                if waiting == "version":
                    time.sleep(1)
                    continue
                parser.error(f"El puerto {args.puerto} está ocupado. Compruebe la instancia abierta o indique --puerto.")
            if args.carpeta is not None or args.paralelo is not None:
                parser.error("El puerto ya está en uso. Cierre la instancia anterior para cambiar sus opciones.")
            if state.get("revision") == current:
                print(f"DermaDose ya está en marcha en {url}", flush=True)
                if not args.sin_navegador:
                    webbrowser.open(url)
                return 0
            message = (f"Hay otra versión abierta en {url} Cuando terminen los trabajos, cierre la consola "
                       f"anterior del puerto {args.puerto}, no esta ventana.")
            if not interactive:
                parser.error(message)
            if waiting != "version":
                print(message, "Esta ventana continuará automáticamente.", flush=True)
                waiting = "version"
            time.sleep(2)
            continue
        if not server.rooms_busy:
            break
        server.server_close()
        message = ("Otra ventana de DermaDose usa las mismas salas. Cuando terminen los trabajos, "
                   "cierre las consolas anteriores de DermaDose.")
        if not interactive:
            parser.error(message)
        print(message, flush=True)
        input("Pulse Intro en esta ventana para reintentar. ")
        waiting = None

    with server:
        server.revision = current
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"DermaDose está en marcha en {url}. Cierre esta ventana para salir.", flush=True)
        if not args.sin_navegador:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
