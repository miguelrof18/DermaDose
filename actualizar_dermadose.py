"""Actualización conservadora del lanzador Windows antes de importar DermaDose."""
import os
from pathlib import Path
import subprocess


def git(*args):
    return subprocess.check_output(
        ["git", *args], text=True, timeout=35,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
    ).strip()


def actualizar():
    if not Path(".git").exists():
        print("Copia sin Git. Se inicia la versión instalada.")
        return
    try:
        if git("branch", "--show-current") != "main":
            print("Rama distinta de main. Se conserva la versión local.")
            return
        print("Comprobando actualizaciones de DermaDose...", flush=True)
        git("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
        # Git conserva los cambios independientes y rechaza los que se pisarían.
        if git("rev-parse", "HEAD") != git("rev-parse", "origin/main"):
            git("-c", "merge.autoStash=false", "merge", "--ff-only", "origin/main")
        print("DermaDose", git("rev-parse", "--short", "HEAD"))
    except (OSError, subprocess.SubprocessError) as error:
        print(f"No se pudo actualizar. Se inicia la versión local. {error}")


if __name__ == "__main__":
    actualizar()
