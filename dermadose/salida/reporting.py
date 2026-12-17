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


def save_results(calculation: Calculation, directory: str | Path, *, audit: dict, viewer: bool = False) -> dict[str, str]:
    """Guarda los resultados compactos del caso (organización en ``dermadose.salida.archivos``)."""
    from dermadose.salida.archivos import AUDITORIA, FIGURAS, escribir_json, guardar_mapa
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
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
    for old in ("resultados.json", "RESUMEN.md", "eventos.xlsx", "mapa_2d.png", "mapa_3d.png", "histograma_dosis_area.png") + (() if viewer else ("mapa_3d_interactivo.html",)):
        if (directory/old).is_file():
            (directory/old).unlink()
    for name in ("mapa_3d.png", "histograma_dosis_area.png"):
        (directory / FIGURAS / name).unlink(missing_ok=True)
    histogram = calculation.summary["surface_metrics"]["cumulative_dose_area_histogram"]
    dah_path = directory/"histograma_dosis_area.csv"
    with dah_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dose_threshold_gy", "area_at_least_cm2"])
        writer.writerows(zip(histogram["dose_gy"], histogram["area_at_least_cm2"]))
    files = {"summary": json_path, "numeric_map": raw_path, "events": csv_path,
             "dose_area_csv": dah_path}
    if viewer:
        from dermadose.salida.interactive import save_interactive
        interactive_path = directory/"mapa_3d_interactivo.html"
        save_interactive(calculation, interactive_path)
        files["interactive_3d"] = interactive_path
    return {k: str(v) for k, v in files.items()}
