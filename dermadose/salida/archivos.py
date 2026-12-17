"""Organización de los resultados de un caso (desde la versión 0.21.0).

    CASO/resultados/
        informe_dosimetrico.pdf       informe para la historia clínica
        resumen.json                  métricas principales, planas (una fila de la base de datos)
        eventos.csv                   un evento por fila: parámetros, kerma y dosis en la PSD
        histograma_dosis_area.csv     área que recibe al menos cada nivel de dosis
        mapa_dosis.npz                mapa acumulado (float32) y huella de la malla compartida
        figuras/                      mapa_3d.png, histograma_dosis_area.png
        auditoria/                    resultados.json.gz, configuracion_efectiva.json,
                                      seleccion_entrada.json, diagnostico_geometria.json
        mapa_3d_interactivo.html      solo con --visor (en la aplicación, al pedirlo)

    CARPETA_DE_CASOS/_mallas/<huella>.npz   malla (vértices y caras) compartida por los casos
                                            con el mismo maniquí y la misma colocación

y una base SQLite común, ``dermadose.sqlite``, en la carpeta que contiene los casos
(``dermadose.salida.base_datos``). Las funciones de lectura aceptan también la
organización anterior (todo en ``resultados/`` y ``resultados.json`` sin comprimir).
"""
from __future__ import annotations

import gzip
from uuid import uuid4
import json
from pathlib import Path

import numpy as np

AUDITORIA = "auditoria"
FIGURAS = "figuras"


def ruta_auditoria(resultados: str | Path, nombre: str) -> Path:
    """Ruta de un fichero de auditoría; la nueva si existe o si no hay ninguna."""
    resultados = Path(resultados)
    nueva, antigua = resultados/AUDITORIA/nombre, resultados/nombre
    return antigua if antigua.is_file() and not nueva.is_file() else nueva


def escribir_json(ruta: Path, datos, *, comprimido: bool = False) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(datos, indent=None if comprimido else 2, ensure_ascii=False, allow_nan=False) + "\n"
    if comprimido:
        with gzip.open(ruta, "wt", encoding="utf-8", compresslevel=6) as f:
            f.write(texto)
    else:
        ruta.write_text(texto, encoding="utf-8")
    return ruta


def leer_resultados(resultados: str | Path) -> dict:
    """``resultados.json`` completo del caso, comprimido (actual) o no (anterior)."""
    resultados = Path(resultados)
    for ruta in (resultados/AUDITORIA/"resultados.json.gz", resultados/"resultados.json.gz"):
        if ruta.is_file():
            with gzip.open(ruta, "rt", encoding="utf-8") as f:
                return json.load(f)
    return json.loads((resultados/"resultados.json").read_text(encoding="utf-8"))


def leer_json_auditoria(resultados: str | Path, nombre: str) -> dict:
    ruta = ruta_auditoria(resultados, nombre)
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.is_file() else {}


MALLAS = "_mallas"
_NIVELES_MALLAS = 6


def huella_malla(vertices, caras) -> str:
    """SHA-256 de los vértices (float32) y las caras (int32) tal como se guardan."""
    import hashlib
    v = np.ascontiguousarray(vertices, dtype=np.float32)
    f = np.ascontiguousarray(caras, dtype=np.int32)
    h = hashlib.sha256(b"dermadose-mesh-1")
    for a in (v, f):
        h.update(str(a.shape).encode()); h.update(a.tobytes())
    return h.hexdigest()


def almacen_mallas_usuario() -> Path:
    import os
    return Path(os.environ.get("DERMADOSE_MALLAS") or Path.home()/".dermadose"/"mallas")


def _almacenes_mallas(ruta: Path) -> list[Path]:
    """Carpetas ``_mallas`` donde buscar, de la más cercana al caso a la del usuario."""
    candidatos, actual = [], Path(ruta).resolve().parent
    for _ in range(_NIVELES_MALLAS):
        candidatos.append(actual/MALLAS)
        if actual.parent == actual:
            break
        actual = actual.parent
    return [*candidatos, almacen_mallas_usuario()]


def _almacen_escritura(ruta: Path) -> Path:
    """La carpeta de casos (la que tiene ``dermadose.sqlite`` o ya un ``_mallas``); si no, la del usuario."""
    actual = Path(ruta).resolve().parent
    for _ in range(_NIVELES_MALLAS):
        if (actual/MALLAS).is_dir() or (actual/"dermadose.sqlite").is_file():
            return actual/MALLAS
        if actual.parent == actual:
            break
        actual = actual.parent
    return almacen_mallas_usuario()


def guardar_malla(almacen: Path, vertices, caras) -> str:
    """Guarda la malla una sola vez en ``almacen/<huella>.npz`` y devuelve la huella."""
    huella = huella_malla(vertices, caras)
    destino = Path(almacen)/f"{huella}.npz"
    if not destino.is_file():
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_name(f".{huella}.{uuid4().hex}.tmp.npz")
        np.savez_compressed(tmp, vertices_mm=np.asarray(vertices, dtype=np.float32),
                            faces=np.asarray(caras, dtype=np.int32), format=np.asarray("dermadose-mesh-1"))
        tmp.replace(destino)
    return huella


def cargar_malla(huella: str, desde: Path) -> tuple[np.ndarray, np.ndarray]:
    """Vértices y caras de la malla compartida ``huella``, comprobando que es la misma."""
    if not (isinstance(huella, str) and len(huella) == 64 and all(c in "0123456789abcdef" for c in huella)):
        raise ValueError(f"Huella de malla no válida en {desde}.")
    for almacen in _almacenes_mallas(desde):
        ruta = almacen/f"{huella}.npz"
        if ruta.is_file():
            with np.load(ruta, allow_pickle=False) as f:
                v, c = f["vertices_mm"], f["faces"]
            if huella_malla(v, c) == huella:
                return v, c
    raise FileNotFoundError(f"Falta la malla {huella[:12]}… de {desde}: debe estar en una carpeta {MALLAS} "
                            f"de la carpeta de casos o en {almacen_mallas_usuario()}. Recalcula el caso para rehacerla.")


def guardar_mapa(ruta: Path, *, dose_gy, surface, coordinate_system: str | None = None) -> Path:
    """Mapa acumulado compacto: dosis en float32.

    Con malla, la malla (vértices y caras) se guarda una sola vez en la carpeta ``_mallas`` de la carpeta
    de casos y el mapa solo lleva su huella (``mesh_sha256``, formato ``dermadose-map-3``): todos los
    casos con el mismo maniquí y la misma colocación la comparten. Si no se puede escribir allí, la malla
    va dentro del mapa, como antes (``dermadose-map-2``).
    """
    ruta = Path(ruta)
    datos = {"dose_gy": np.asarray(dose_gy, dtype=np.float32), "format": np.asarray("dermadose-map-2")}
    if surface.mesh is not None:
        vertices = np.asarray(surface.mesh.vertices, dtype=np.float32)
        caras = np.asarray(surface.mesh.faces, dtype=np.int32)
        try:
            huella = guardar_malla(_almacen_escritura(ruta), vertices, caras)
            datos.update(mesh_sha256=np.asarray(huella), format=np.asarray("dermadose-map-3"))
        except OSError:
            datos.update(vertices_mm=vertices, faces=caras)
    else:
        datos.update(patient_points_mm=np.asarray(surface.points_mm, dtype=np.float32),
                     normals=np.asarray(surface.normals, dtype=np.float32),
                     area_mm2=np.asarray(surface.area_mm2, dtype=np.float32),
                     axis_rows=surface.axes[0], axis_columns=surface.axes[1])
    if coordinate_system:
        datos["patient_coordinate_system"] = np.asarray(coordinate_system)
    np.savez_compressed(ruta, **datos)
    return ruta


def cargar_mapa(resultados_o_npz: str | Path) -> dict:
    """Mapa del caso como diccionario de arrays, con puntos, normales y áreas de cada cara.

    Con malla, los centroides, las normales y las áreas se recalculan de vértices y caras
    (son los puntos de cálculo del motor). Acepta el formato anterior, que los guardaba.
    """
    ruta = Path(resultados_o_npz)
    if ruta.is_dir():
        ruta = ruta/"mapa_dosis.npz"
    with np.load(ruta, allow_pickle=False) as f:
        m = {k: f[k] for k in f.files}
    if "mesh_sha256" in m and "faces" not in m:
        m["vertices_mm"], m["faces"] = cargar_malla(str(m["mesh_sha256"]), ruta)
    caras = m.get("faces")
    if caras is not None and caras.size and "patient_points_mm" not in m:
        v = np.asarray(m["vertices_mm"], dtype=float)
        tri = v[np.asarray(caras, dtype=np.int64)]
        cruz = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
        doble = np.linalg.norm(cruz, axis=1)
        m["patient_points_mm"] = tri.mean(axis=1)
        m["normals"] = cruz/np.maximum(doble, 1e-300)[:, None]
        m["area_mm2"] = .5*doble
    m.setdefault("vertices_mm", np.zeros((0, 3)))
    m.setdefault("faces", np.zeros((0, 3), dtype=int))
    m["dose_gy"] = np.asarray(m["dose_gy"], dtype=float)
    return m
