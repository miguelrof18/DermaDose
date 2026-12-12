"""Rutas de trabajo compatibles con los nombres largos de Windows."""

import os
from pathlib import Path


def extended_path(path: Path) -> Path:
    if os.name == "nt":
        absolute = str(path.absolute())
        if not absolute.startswith("\\\\?\\"):
            return Path("\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute)
    return path
