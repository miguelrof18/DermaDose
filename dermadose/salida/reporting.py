"""Informes anonimizados y mapas. Nunca exporta PatientName/PatientID."""
from __future__ import annotations

from pathlib import Path
import csv
import json

import numpy as np

from dermadose.calculo.engine import Calculation


def _event_rows(calculation: Calculation) -> list[dict]:
    """Una fila por evento: kerma, dosis máxima y dosis en el punto de la PSD."""
    psd = {c.get("event_uid"): c for c in (calculation.summary.get("global_psd_event_contributions") or [])
           if isinstance(c, dict)}
    rows = []
    for idx, rep in enumerate(calculation.summary["events"], start=1):
        c = psd.get(rep["event_uid"], {})
        rows.append({"event_index": idx, "event_uid": rep["event_uid"], "plane": rep["plane"],
                     "ka_r_gy": rep["ka_r_gy"], "kap_gy_m2": rep["kap_gy_m2"], "maximum_gy": rep["maximum_gy"],
                     "dose_at_psd_gy": c.get("dose_at_global_psd_point_gy"),
                     "irradiated_cells": rep["irradiated_cells"], "sweep_assumed": rep["uniform_sweep_assumed"]})
    return rows


def save_results(calculation: Calculation, directory: str | Path, *, audit: dict, viewer: bool = False,
                 figures: bool = True) -> dict[str, str]:
    """``figures=False`` omite las figuras PNG (las posiciones de prueba del visor interactivo)."""
    """Guarda los resultados compactos del caso (organización en ``dermadose.salida.archivos``)."""
    from dermadose.salida.archivos import AUDITORIA, FIGURAS, escribir_json, guardar_mapa
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory/FIGURAS).mkdir(exist_ok=True)
    report = {**calculation.summary, "audit": audit}
    json_path = escribir_json(directory/AUDITORIA/"resultados.json.gz", report, comprimido=True)
    raw_path = guardar_mapa(directory/"mapa_dosis.npz", dose_gy=calculation.total_gy.reshape(calculation.surface.shape),
                            surface=calculation.surface, coordinate_system=report.get("patient_coordinate_system"))
    csv_path = directory/"eventos.csv"
    rows = _event_rows(calculation)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["event_index"])
        writer.writeheader()
        writer.writerows(rows)
    # Ficheros de la organización anterior que ya no se escriben: se retiran para no mezclar versiones.
    for old in ("resultados.json", "RESUMEN.md", "mapa_2d.png", "mapa_3d.png", "histograma_dosis_area.png") + (() if viewer else ("mapa_3d_interactivo.html",)):
        if (directory/old).is_file():
            (directory/old).unlink()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize, ListedColormap, LinearSegmentedColormap
    dose_palette = LinearSegmentedColormap.from_list(
        "dermadose", [(0.00, "#2ca25f"), (0.33, "#ffe34d"),
                      (0.67, "#fb8c00"), (1.00, "#d7191c")])
    ct_lps = report.get("patient_coordinate_system") == "CT_LPS_mm"
    if calculation.surface.kind == "mesh":
        shades = dose_palette(np.linspace(0, 1, 256))
        shades[0] = [.26, .29, .32, 1.]
        palette = ListedColormap(shades)
    else:
        palette = dose_palette
    # Three-dimensional spatial depiction uses the same dose values/point order.
    map3_path = directory/FIGURAS/"mapa_3d.png"
    if not figures:
        pass
    elif calculation.surface.mesh is not None:
        # Orthographic views with a depth buffer: the near skin hides the far
        # skin, so posterior fields are not covered by the anterior surface.
        from dermadose.salida.surface_views import save_surface_views
        save_surface_views(map3_path, calculation.surface.mesh.vertices, calculation.surface.mesh.faces,
                           calculation.total_gy, calculation.surface.normals, ct_lps=ct_lps,
                           palette=dose_palette, no_dose_rgb=tuple(shades[0][:3]),
                           title="Dosis en piel acumulada · vistas de la malla (INVESTIGACIÓN)")
    else:
        fig = plt.figure(figsize=(8, 7))
        ax3 = fig.add_subplot(111, projection="3d")
        points = calculation.surface.points_mm
        norm = Normalize(vmin=0, vmax=max(1e-12, float(np.max(calculation.total_gy))))
        sc = ax3.scatter(points[:, 0], points[:, 1], points[:, 2],
                         c=calculation.total_gy, s=4, cmap=palette, norm=norm)
        ax3.set_xlabel("x [mm]")
        ax3.set_ylabel("y [mm]")
        ax3.set_zlabel("z [mm]")
        fig.colorbar(sc, ax=ax3, label="Gy", shrink=.7)
        fig.suptitle("Distribución de dosis, geometría de investigación")
        fig.tight_layout()
        fig.savefig(map3_path, dpi=150)
        plt.close(fig)
    from dermadose.salida.interactive import save_interactive
    histogram = calculation.summary["surface_metrics"]["cumulative_dose_area_histogram"]
    dah_path = directory/"histograma_dosis_area.csv"
    with dah_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dose_threshold_gy", "area_at_least_cm2"])
        writer.writerows(zip(histogram["dose_gy"], histogram["area_at_least_cm2"]))
    dah_image = directory/FIGURAS/"histograma_dosis_area.png"
    if not figures:
        files = {"summary": json_path, "numeric_map": raw_path, "events": csv_path, "dose_area_csv": dah_path}
        if viewer:
            save_interactive(calculation, directory/"mapa_3d_interactivo.html")
            files["interactive_3d"] = directory/"mapa_3d_interactivo.html"
        return {k: str(v) for k, v in files.items()}
    fig, axis = plt.subplots(figsize=(7, 4))
    areas = list(histogram["area_at_least_cm2"])
    # At 0+, restrict plotting to irradiated area. CSV retains A(D>=0).
    areas[0] = calculation.summary["surface_metrics"]["irradiated_surface"]["area_cm2"]
    axis.step(np.asarray(histogram["dose_gy"])*1000, areas, where="post", color="#b95a09")
    axis.set(xlabel="Umbral [mGy]", ylabel="Superficie [cm²]", title="Histograma dosis–área · piel irradiada")
    axis.grid(alpha=.2); fig.tight_layout()
    dah_image = directory/FIGURAS/"histograma_dosis_area.png"
    fig.savefig(dah_image, dpi=150); plt.close(fig)
    files = {"summary": json_path, "numeric_map": raw_path, "events": csv_path, "map_3d": map3_path,
             "dose_area_csv": dah_path, "dose_area_plot": dah_image}
    if viewer:
        interactive_path = directory/"mapa_3d_interactivo.html"
        save_interactive(calculation, interactive_path)
        files["interactive_3d"] = interactive_path
    return {k: str(v) for k, v in files.items()}
