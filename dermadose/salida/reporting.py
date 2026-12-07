"""Informes anonimizados y mapas. Nunca exporta PatientName/PatientID."""
from __future__ import annotations

from pathlib import Path
import csv
import json

import numpy as np

from dermadose.calculo.engine import Calculation


def _results_overview(report: dict) -> str:
    """Explain the main metrics and where to find the detailed results."""
    def dose(value):
        return "no calculada" if value is None else f"{value * 1000:.2f} mGy"

    skin = report["surface_metrics"]["irradiated_surface"]
    points = report.get("psd_point_patient_mm")
    location = (
        ", ".join(f"{value:.1f}" for value in points) + " mm (x, y, z)"
        if points is not None else "no calculada"
    )
    if report.get("patient_coordinate_system") == "CT_LPS_mm":
        location += " en el TC (izquierda, posterior, cabeza)"
    neighbourhood = report.get("psd_neighbourhood_1cm2") or {}
    support = (report.get("placement_chain") or {}).get("support_adjustment") or {}
    extra = []
    if support.get("status") in ("lifted", "lowered"):
        lift = float(support["vertical_lift_mm"])
        extra.append(f"- **Apoyo del paciente:** la malla se {'elevó' if lift > 0 else 'bajó'} {abs(lift):.0f} mm: "
                     "la espalda, no el anclaje marcado, apoya en la colchoneta (placement_chain.support_adjustment).")
    kernel = report.get("scatter_kernel")
    if kernel:
        span = kernel.get("length_cm_range") or [None, None]
        lengths = (f"λ = {span[0]:.1f}–{span[1]:.1f} cm" if span[0] is not None and span[1] - span[0] > 0.05
                   else f"λ = {span[0]:.1f} cm" if span[0] is not None else "sin eventos irradiados")
        extra.append("- **Retrodispersión:** repartida con el núcleo calibrado con las tablas k_BS "
                     f"({lengths}): baja en los bordes y llega a la piel vecina. La superficie irradiada "
                     "incluye la que solo recibe dispersión (scatter_kernel; docs/dispersion_fuera_campo.md).")
    return "\n".join([
        "# Resumen de DermaDose",
        "",
        "- **Dosis pico puntual (PSD):** " + dose(report["psd_point_gy"]),
        "- **Dosis pico media en 1 cm²:** " + dose(neighbourhood.get("dose_gy")),
        "- **Ubicación del pico en el modelo:** " + location,
        "- **Dosis media de la superficie irradiada:** " + dose(skin["dmean_gy"]),
        f"- **Superficie irradiada:** {skin['area_cm2']:.1f} cm²",
        f"- **Eventos del cálculo:** {report['event_count']}",
        "- **Magnitud calculada:** " + report["quantity"],
        *extra,
        "",
        "Estimación de investigación sin validación clínica.",
        "",
        "## Qué archivo abrir",
        "",
        "- **mapa_3d_interactivo.html:** explora dónde se acumula la dosis sobre la superficie.",
        "- **mapa_2d.png y mapa_3d.png:** imágenes del mapa para una revisión rápida; con malla, mapa_3d.png muestra las vistas posterior, anterior y laterales con isodosis del 25, 50 y 75 % del máximo.",
        "- **eventos.csv:** kerma de referencia, dosis máxima y puntos irradiados por evento.",
        "- **histograma_dosis_area.png y .csv:** superficie que recibe al menos cada nivel de dosis.",
        "- **resultados.json:** métricas detalladas, hipótesis y trazabilidad del cálculo.",
        "- **mapa_dosis.npz:** datos numéricos para análisis con Python.",
        "",
    ])


def save_results(calculation: Calculation, directory: str | Path, *, audit: dict) -> dict[str, str]:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    report = {**calculation.summary, "audit": audit}
    json_path = directory/"resultados.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)+"\n", encoding="utf-8")
    raw_path = directory/"mapa_dosis.npz"
    np.savez_compressed(raw_path, dose_gy=calculation.total_gy.reshape(calculation.surface.shape),
                        event_dose_gy=np.asarray(calculation.event_maps_gy, dtype=float).reshape(
                            (len(calculation.event_maps_gy),) + calculation.surface.shape),
                        event_uid=np.asarray([ev["event_uid"] for ev in calculation.summary["events"]]),
                        patient_points_mm=calculation.surface.points_mm,
                        normals=calculation.surface.normals, area_mm2=calculation.surface.area_mm2,
                        axis_rows=calculation.surface.axes[0], axis_columns=calculation.surface.axes[1],
                        vertices_mm=(calculation.surface.mesh.vertices if calculation.surface.mesh is not None else np.zeros((0, 3))),
                        faces=(calculation.surface.mesh.faces if calculation.surface.mesh is not None else np.zeros((0, 3), dtype=int)),
                        **({"patient_coordinate_system": report["patient_coordinate_system"]}
                           if "patient_coordinate_system" in report else {}))
    csv_path = directory/"eventos.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["event_index", "plane", "ka_r_gy", "kap_gy_m2",
                                                    "maximum_gy", "irradiated_cells", "sweep_assumed"])
        writer.writeheader()
        for idx, ev in enumerate(calculation.summary["events"], start=1):
            writer.writerow({"event_index": idx, "plane": ev["plane"], "ka_r_gy": ev["ka_r_gy"],
                             "kap_gy_m2": ev["kap_gy_m2"], "maximum_gy": ev["maximum_gy"],
                             "irradiated_cells": ev["irradiated_cells"],
                             "sweep_assumed": ev["uniform_sweep_assumed"]})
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
    fig, ax = plt.subplots(figsize=(6, 8) if calculation.surface.kind == "mesh" else (10, 5))
    ax.set_title(f"{calculation.summary['quantity']} (INVESTIGACIÓN, SIN VALIDACIÓN CLÍNICA)")
    dose = calculation.total_gy.reshape(calculation.surface.shape)
    if calculation.surface.kind == "mesh":
        points = calculation.surface.points_mm
        # A projection overlays surfaces; the 3D picture contains the real faces.
        order = np.argsort(calculation.total_gy)
        im = ax.scatter(points[order, 0], points[order, 2 if ct_lps else 1], c=calculation.total_gy[order],
                        s=3, cmap=palette, vmin=0, linewidths=0)
        ax.set_aspect("equal")
        ax.set_xlabel("x lateral paciente [mm]")
        ax.set_title("Proyección de caras triangulares\n(superficies superpuestas)", fontsize=11)
    else:
        y, x = calculation.surface.axes
        extent = [float(x.min()), float(x.max()), float(y.min()), float(y.max())]
        im = ax.imshow(dose, origin="lower", aspect="auto", extent=extent, cmap=palette,
                       interpolation="nearest", vmin=0)
        if calculation.surface.kind == "ellipse":
            ax.set_xlabel("ángulo circunferencial θ [rad]")
        else:
            ax.set_xlabel("posición lateral local [mm]")
    ax.set_ylabel("z craneal TC [mm]" if ct_lps else "posición longitudinal local [mm]")
    fig.colorbar(im, ax=ax, label="Gy")
    fig.tight_layout()
    map_path = directory/"mapa_2d.png"
    fig.savefig(map_path, dpi=150)
    plt.close(fig)
    # Three-dimensional spatial depiction uses the same dose values/point order.
    map3_path = directory/"mapa_3d.png"
    if calculation.surface.mesh is not None:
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
    fig, axis = plt.subplots(figsize=(7, 4))
    areas = list(histogram["area_at_least_cm2"])
    # At 0+, restrict plotting to irradiated area. CSV retains A(D>=0).
    areas[0] = calculation.summary["surface_metrics"]["irradiated_surface"]["area_cm2"]
    axis.step(np.asarray(histogram["dose_gy"])*1000, areas, where="post", color="#b95a09")
    axis.set(xlabel="Umbral [mGy]", ylabel="Superficie [cm²]", title="Histograma dosis–área · piel irradiada")
    axis.grid(alpha=.2); fig.tight_layout()
    dah_image = directory/"histograma_dosis_area.png"
    fig.savefig(dah_image, dpi=150); plt.close(fig)
    interactive_path = directory/"mapa_3d_interactivo.html"
    save_interactive(calculation, interactive_path)
    overview_path = directory/"RESUMEN.md"
    overview_path.write_text(_results_overview(report), encoding="utf-8")
    return {k: str(v) for k, v in {"summary": json_path, "overview": overview_path, "numeric_map": raw_path,
                                     "events": csv_path, "map_2d": map_path, "map_3d": map3_path,
                                     "interactive_3d": interactive_path, "dose_area_csv": dah_path,
                                     "dose_area_plot": dah_image}.items()}
