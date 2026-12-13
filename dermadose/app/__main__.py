"""Arranque de la aplicación DermaDose."""

import argparse
import errno
import json
import time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
import webbrowser

from .relevo import Handover, request_handover, revision
from .servidor import AppServer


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
    deadline = None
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
                if deadline and time.monotonic() < deadline:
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
            if args.sin_navegador:
                parser.error(f"Hay otra versión abierta en {url}")
            if deadline is None:
                if not state.get("trabajos_activos"):
                    try:
                        requested = request_handover(args.puerto, state.get("revision"), current)
                    except OSError:
                        requested = False
                    if requested:
                        print("Actualizando la instancia local de DermaDose...", flush=True)
                        deadline = time.monotonic() + 10
            if deadline and time.monotonic() < deadline:
                time.sleep(.4)
                continue
            if state.get("trabajos_activos") or deadline:
                print("Se conserva la sesión abierta. Vuelva a iniciar al terminar la cola.", flush=True)
            else:
                print(f"La versión anterior del puerto {args.puerto} no admite el relevo automático. "
                      "Cierre su consola una vez y abra de nuevo el lanzador.", flush=True)
            webbrowser.open(url)
            return 0
        if not server.rooms_busy:
            break
        server.server_close()
        parser.error("Otra instancia usa las salas de esta carpeta. No se ha abierto una segunda cola.")

    with server:
        server.revision = current
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"DermaDose está en marcha en {url}. Cierre esta ventana para salir.", flush=True)
        if not args.sin_navegador:
            webbrowser.open(url)
        handover = Handover(server)
        try:
            if args.carpeta is None and args.paralelo is None and not args.sin_navegador:
                try:
                    handover.start()
                except OSError as exc:
                    print(f"No se pudo habilitar el relevo automático: {exc}")
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            handover.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
