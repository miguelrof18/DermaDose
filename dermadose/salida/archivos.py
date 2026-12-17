"""Organización de los resultados de un caso (desde la versión 0.21.0).

    CASO/resultados/
        informe_dosimetrico.pdf       informe para la historia clínica
        resumen.json                  métricas principales, planas (una fila de la base de datos)
        eventos.csv                   un evento por fila: parámetros, kerma y dosis en la PSD
        eventos.xlsx                  un evento por fila: entradas del RDSR, isocentro sobre el tablero
                                      y factores (CF, T, BSF, f, distancia) en el máximo del evento
        histograma_dosis_area.csv     área que recibe al menos cada nivel de dosis
        mapa_dosis.npz                mapa acumulado (float32) y malla (vértices y caras)
        figuras/                      mapa_3d.png, histograma_dosis_area.png
        auditoria/                    resultados.json.gz, configuracion_efectiva.json,
                                      seleccion_entrada.json, diagnostico_geometria.json
        mapa_3d_interactivo.html      solo con --visor

y una base SQLite común, ``dermadose.sqlite``, en la carpeta que contiene los casos
(``dermadose.salida.base_datos``). Las funciones de lectura aceptan también la
organización anterior (todo en ``resultados/`` y ``resultados.json`` sin comprimir).
"""
from __future__ import annotations

import gzip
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


def guardar_mapa(ruta: Path, *, dose_gy, surface, coordinate_system: str | None = None) -> Path:
    """Mapa acumulado compacto: dosis en float32; con malla, solo vértices y caras."""
    datos = {"dose_gy": np.asarray(dose_gy, dtype=np.float32), "format": np.asarray("dermadose-map-2")}
    if surface.mesh is not None:
        datos["vertices_mm"] = np.asarray(surface.mesh.vertices, dtype=np.float32)
        datos["faces"] = np.asarray(surface.mesh.faces, dtype=np.int32)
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
