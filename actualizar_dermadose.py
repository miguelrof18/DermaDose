"""Actualización conservadora del lanzador Windows antes de importar DermaDose."""
import os
from pathlib import Path
import subprocess


def git(*args):
    return subprocess.check_output(
        ["git", *args], text=True, encoding="utf-8", errors="replace", stderr=subprocess.PIPE,
        timeout=35 if args[0] == "fetch" else None,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
    ).strip()


def integrar(destino):
    """Comprobar el resultado sin tocar el directorio de trabajo antes de actualizar."""
    if git("rev-parse", "HEAD") == destino:
        return
    git("merge-base", "--is-ancestor", "HEAD", destino)
    if git("diff", "--cached", "--name-only"):
        print("Actualización pendiente. Se conservan los cambios preparados para confirmar en Git.")
        return
    # stash create solo genera un objeto de prueba. No cambia los archivos ni la lista de stashes.
    copia = git("stash", "create")
    if copia:
        try:
            git("merge-tree", "--write-tree", destino, copia)
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
            print("Actualización pendiente. Hay cambios incompatibles con GitHub. Se conserva la versión local.")
            return
    git("merge", "--ff-only", "--autostash", destino)
    if copia:
        print("Actualización completada conservando los cambios locales.")


def actualizar():
    if not Path(".git").exists():
        print("Copia sin Git. Se inicia la versión instalada.")
        return
    try:
        if git("ls-files", "--unmerged"):
            raise SystemExit("Hay conflictos de Git sin resolver. Revise git status antes de iniciar DermaDose.")
        if git("branch", "--show-current") != "main":
            print("Rama distinta de main. Se conserva la versión local.")
            return
        print("Comprobando actualizaciones de DermaDose...", flush=True)
        git("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
        integrar(git("rev-parse", "origin/main"))
        if git("ls-files", "--unmerged"):
            raise SystemExit("Git no pudo restaurar todos los cambios. Revise git status y git stash list.")
        print("DermaDose", git("rev-parse", "--short", "HEAD"))
    except (OSError, subprocess.SubprocessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            if git("ls-files", "--unmerged"):
                raise SystemExit("Conflicto de Git. Revise git status y git stash list.") from error
            if error.cmd[1] == "merge-base":
                print("La rama local ha divergido. Se conserva la versión instalada.")
                return
            if error.cmd[1] != "fetch":
                print("Actualización pendiente. Revise git status. Se conserva la versión local.")
                return
        print("GitHub no está disponible. Se inicia la versión instalada.")


if __name__ == "__main__":
    actualizar()
