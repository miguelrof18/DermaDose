"""Reconstrucción de la base en un fichero temporal para publicar al finalizar."""

from contextlib import closing
from pathlib import Path
import sys

from dermadose.salida.base_datos import _conectar, registrar_caso
from .resultados import contained_file, results_folder


def rebuild(root, target):
    with closing(_conectar(target)):
        pass
    count = 0
    from .casos import SALAS_DIR
    rooms = root / SALAS_DIR
    room_cases = [c for d in sorted(rooms.iterdir()) if d.is_dir() and not d.is_symlink() for c in sorted(d.iterdir())] \
        if rooms.is_dir() and not rooms.is_symlink() else []
    for case in [*sorted(root.iterdir()), *room_cases]:
        if not case.is_dir() or case.is_symlink() or case.name.startswith((".", "_")) or case == rooms:
            continue
        candidate = case / "resultados" / "mapa_dosis.npz"
        if not candidate.is_file():
            continue
        folder = results_folder(root, case.name)
        contained_file(folder, candidate)
        if any(path.is_symlink() or not path.resolve().is_relative_to(folder) for path in folder.rglob("*")):
            raise PermissionError("Ficheros externos en los resultados de " + case.name)
        print(f"Calculando índice · {case.name}", flush=True)
        registrar_caso(folder, target)
        count += 1
    print(f"Base reconstruida · {count} casos", flush=True)


if __name__ == "__main__":
    try:
        rebuild(Path(sys.argv[1]), Path(sys.argv[2]))
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR CONTROLADO: {exc}", file=sys.stderr)
        raise SystemExit(2)
