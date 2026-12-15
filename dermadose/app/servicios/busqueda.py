"""Búsqueda exacta de pacientes sin devolver identificadores a los listados."""
from pathlib import Path
import sqlite3

from dermadose.salida.base_datos import NOMBRE_BASE, clave_paciente


def terms(text):
    if not isinstance(text, str) or len(text) > 256:
        raise ValueError("Identificador de búsqueda no válido.")
    text = text.strip()
    return (clave_paciente(text), text.lower()) if text else ()


def registered(root):
    """Respaldo para cálculos anteriores cuyo RDSR ya no está disponible."""
    path = Path(root).resolve() / NOMBRE_BASE
    if not path.is_file() or path.resolve() != path:
        return {}
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
        try:
            return dict(db.execute("SELECT caso_id,paciente_clave FROM casos WHERE paciente_clave IS NOT NULL"))
        finally:
            db.close()
    except sqlite3.Error:
        return {}


def room_index(con):
    con.execute("""CREATE TABLE IF NOT EXISTS claves_busqueda (
        procedimiento TEXT PRIMARY KEY REFERENCES procedimientos(id) ON DELETE CASCADE,
        clave TEXT)""")


def index_room_history(con, root, room, incoming_path):
    """Indexar una sola vez las copias de RDSR retenidas antes de introducir el buscador."""
    from . import casos
    room_index(con)
    missing = con.execute("""SELECT p.id, p.carpeta FROM procedimientos p
        LEFT JOIN claves_busqueda c ON c.procedimiento=p.id
        WHERE p.sala=? AND c.procedimiento IS NULL""", (room,)).fetchall()
    if not missing:
        return
    fallback = registered(root)
    for identifier, carpeta in missing:
        carpeta = carpeta or "sala-" + identifier
        if len(identifier) != 32 or any(ch not in "0123456789abcdef" for ch in identifier):
            continue
        key = fallback.get(carpeta)
        try:
            source = incoming_path(root, identifier)
            if not source.is_file():
                folder = casos.resolve_case(root, carpeta)
                source = casos.case_file(folder, "rdsr.dcm")
            key = casos.cached(casos.header, source)[2] or key
        except (OSError, ValueError, EOFError):
            if not key:
                continue
        con.execute("INSERT OR IGNORE INTO claves_busqueda VALUES (?,?)", (identifier, key))
