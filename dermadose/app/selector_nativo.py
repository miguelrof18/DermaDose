"""Native folder picker in a separate process, keeping Tk on its main thread."""
import json
import subprocess
import sys
import threading
from pathlib import Path

_LOCK = threading.Lock()
_SCRIPT = """
import json, sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
try:
    path = filedialog.askdirectory(parent=root, title='DermaDose - Seleccionar carpeta',
                                   initialdir=sys.argv[1] or None, mustexist=True)
    print(json.dumps({'ruta': path or None}))
finally:
    root.destroy()
"""


def choose_folder(initial=""):
    if not isinstance(initial, str):
        raise ValueError("La ruta debe ser texto.")
    if sys.platform != "win32":
        raise ValueError("Este selector requiere Windows. Usa Explorar carpetas.")
    if not _LOCK.acquire(blocking=False):
        raise ValueError("Ya hay un selector de carpetas abierto.")
    try:
        start = initial if initial and Path(initial).is_dir() else ""
        result = subprocess.run(
            [sys.executable, "-c", _SCRIPT, start], capture_output=True,
            text=True, encoding="utf-8", timeout=600,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        if result.returncode:
            raise ValueError("No se pudo abrir el selector de Windows. Usa Explorar carpetas.")
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("El selector de carpetas se cerró por tiempo de espera.") from exc
    finally:
        _LOCK.release()
