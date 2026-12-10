"""Arranque de la aplicación DermaDose."""

import argparse
import errno
import json
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
import webbrowser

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
    settings = dict(folder=str(args.carpeta.resolve()) if args.carpeta else None, parallel=args.paralelo)
    try:
        server = AppServer(args.puerto, **settings)
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, 10048):
            parser.error(str(exc))
        if args.carpeta is None and args.paralelo is None:
            try:
                with build_opener(ProxyHandler({})).open(url + "api/estado", timeout=1) as response:
                    existing = json.load(response).get("aplicacion") == "dermadose-app"
            except (OSError, ValueError, AttributeError):
                existing = False
            if existing:
                print(f"DermaDose ya está en marcha en {url}", flush=True)
                if not args.sin_navegador:
                    webbrowser.open(url)
                return 0
        print(f"El puerto {args.puerto} está ocupado. Se usará un puerto libre.", flush=True)
        server = AppServer(0, **settings)

    with server:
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
    raise SystemExit(main())
