"""Exportar la piel de un maniquí de malla de la ICRP (MRCP) a STL + JSON para DermaDose.

Uso:
    python herramientas/exportar_piel_mrcp.py MRCP_10F.obj --salida dermadose/data --nombre icrp156_10f \
        --sexo F --edad-min 7.5 --edad-max 12.5 --peso-kg 32 --talla-cm 138 --publicacion 156

Hace lo mismo que se hizo con los adultos (Publicación 145):
1. Toma el grupo ``12200_Skin_surface`` del OBJ (superficie externa de la piel), en cm, y lo pasa a mm
   en los mismos ejes (LPS, sin rotar).
2. Lo subdivide con ``refine_mesh`` (bisección de aristas de más de 5 mm; conserva área y volumen).
3. Calcula el anclaje ``posterior_shoulder_midline_mm``: sección transversal a la altura del extremo
   superior de las cabezas humerales (grupo 1300 de húmeros); punto medio entre los extremos laterales de
   la sección y, a menos de 10 mm de él, el punto más posterior de la piel (y máxima).
4. Escribe el STL binario y su JSON con la huella del OBJ de origen.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PIEL = "12200_Skin_surface"
HUMEROS = ("1300_Humeri_upper_cortical", "1300_Humeri_cortical")
PELVIS = "4100_Pelvis_cortical"
ARISTA_MAX_MM = 5.0


def leer_obj(path: Path, grupos: set[str]):
    """Vértices (cm) y caras (índices desde 0) de los grupos pedidos."""
    vertices, caras, actual = [], {g: [] for g in grupos}, None
    with path.open("r", encoding="latin-1") as fichero:
        for linea in fichero:
            if linea.startswith("v "):
                vertices.append(linea[2:])
            elif linea.startswith("g "):
                actual = linea[2:].strip()
            elif linea.startswith("f ") and actual in caras:
                caras[actual].append([int(p.split("/")[0]) for p in linea.split()[1:4]])
    v = np.loadtxt(vertices, dtype=float) if vertices else np.empty((0, 3))
    return v, {g: np.asarray(f, dtype=np.int64) - 1 for g, f in caras.items() if f}


def seccion(vertices, caras, z):
    """Puntos de corte de la superficie con el plano z."""
    t = vertices[caras]
    puntos = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        a, b = t[:, i], t[:, j]
        cruza = (a[:, 2] - z) * (b[:, 2] - z) < 0
        s = (z - a[cruza, 2]) / (b[cruza, 2] - a[cruza, 2])
        puntos.append(a[cruza] + s[:, None] * (b[cruza] - a[cruza]))
    return np.vstack(puntos)


def anclaje_hombros(vertices, caras, z):
    corte = seccion(vertices, caras, z)
    medio = (corte[:, 0].min() + corte[:, 0].max()) / 2
    cerca = corte[np.abs(corte[:, 0] - medio) < 10.]
    return [float(medio), float(cerca[:, 1].max()), float(z)]


def escribir_stl(path: Path, vertices, caras):
    t = vertices[caras].astype(np.float32)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    registro = np.zeros(len(caras), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    registro["n"], registro["v"] = n, t
    with path.open("wb") as f:
        f.write(b"DermaDose: piel de maniqui ICRP".ljust(80, b" "))
        f.write(struct.pack("<I", len(caras)))
        f.write(registro.tobytes())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("obj", type=Path)
    p.add_argument("--salida", type=Path, required=True)
    p.add_argument("--nombre", required=True, help="Nombre del fichero sin extensión, p. ej. icrp156_10f")
    p.add_argument("--sexo", choices=["M", "F"], required=True)
    p.add_argument("--edad-min", type=float, required=True)
    p.add_argument("--edad-max", type=float, required=True)
    p.add_argument("--edad-referencia", type=float, required=True)
    p.add_argument("--peso-kg", type=float, required=True)
    p.add_argument("--talla-cm", type=float, required=True)
    p.add_argument("--publicacion", default="156")
    a = p.parse_args(argv)

    import trimesh
    from dermadose.geometria.mesh_processing import refine_mesh

    vertices_cm, grupos = leer_obj(a.obj, {PIEL, PELVIS, *HUMEROS})
    if PIEL not in grupos:
        raise SystemExit(f"{a.obj} no tiene el grupo {PIEL}.")
    humeros = next((grupos[g] for g in HUMEROS if g in grupos), None)
    if humeros is None:
        raise SystemExit(f"{a.obj} no tiene el grupo de húmeros (1300).")
    usados, caras = np.unique(grupos[PIEL], return_inverse=True)
    caras = caras.reshape(-1, 3)
    vertices = vertices_cm[usados] * 10.0
    original = trimesh.Trimesh(vertices=vertices, faces=caras, process=False)
    if not (original.is_watertight and original.is_winding_consistent and original.volume > 0):
        raise SystemExit("La piel del OBJ no es una superficie cerrada y orientada hacia fuera.")
    fina = refine_mesh(original, ARISTA_MAX_MM, max_faces=5_000_000)

    z_hombro = float(vertices_cm[np.unique(humeros)][:, 2].max() * 10.0)
    anclaje = anclaje_hombros(original.vertices, original.faces, z_hombro)
    z_pelvis = float(vertices_cm[np.unique(grupos[PELVIS])][:, 2].max() * 10.0) if PELVIS in grupos else None

    a.salida.mkdir(parents=True, exist_ok=True)
    stl = a.salida / f"{a.nombre}.stl"
    escribir_stl(stl, fina.vertices, fina.faces)
    t = fina.triangles
    lados = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
    base = re.sub(r"_\d+$", "", a.obj.stem)          # MRCP_15M_1 (copia descargada dos veces) -> MRCP_15M
    etiqueta = base.split("_")[1] if "_" in base else base
    meta = {
        "mesh_file": stl.name,
        "mesh_sha256": hashlib.sha256(stl.read_bytes()).hexdigest(),
        "coordinate_system": "LPS",
        "length_unit": "mm",
        "posterior_shoulder_midline_mm": anclaje,
        "landmark_definition": (
            f"Sección transversal a la altura del extremo superior de las cabezas humerales (z = {z_hombro:.1f} mm, "
            "grupo 1300 de húmeros). Punto medio entre los extremos laterales de la sección e intersección "
            "posterior con la piel (y máxima) a menos de 10 mm de ese punto medio."),
        "source": (f"ICRP Publication {a.publicacion}, ficheros electrónicos, {base}.obj, grupo {PIEL} "
                   "(superficie externa de la piel), cm -> mm, ejes LPS sin rotar."),
        "source_obj_sha256": hashlib.sha256(a.obj.read_bytes()).hexdigest(),
        "faces": int(len(fina.faces)),
        "volume_l": fina.volume / 1e6,
        "area_m2": fina.area / 1e6,
        "height_mm": float(np.ptp(fina.vertices[:, 2])),
        "pelvis_top_z_mm": z_pelvis,
        "maniqui": {
            "nombre": f"ICRP{a.publicacion}_{etiqueta}",
            "sexo": a.sexo,
            "edad_min": a.edad_min,
            "edad_max": a.edad_max,
            "edad_referencia": a.edad_referencia,
            "peso_kg": a.peso_kg,
            "talla_cm": a.talla_cm,
            "fuente": "Estatura y masa de referencia de la ICRP (Publicación 89)",
        },
        "placement": "head_at_table_edge",
        "refinement": {
            "max_edge_mm": ARISTA_MAX_MM,
            "original_faces": int(len(original.faces)),
            "method": ("bisección de las aristas de más de 5 mm (dermadose.geometria.mesh_processing.refine_mesh); "
                       "conserva área y volumen; no añade detalle anatómico"),
            "face_area_mm2": {"median": round(float(np.median(lados)), 2), "p95": round(float(np.percentile(lados, 95)), 2),
                              "max": round(float(lados.max()), 2)},
        },
    }
    (a.salida / f"{a.nombre}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("mesh_file", "faces", "volume_l", "area_m2", "height_mm",
                                           "posterior_shoulder_midline_mm")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
