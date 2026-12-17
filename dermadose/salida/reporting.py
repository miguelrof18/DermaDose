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


EVENT_TYPES = {"P5-06000": "Fluoroscopy", "44491008": "Fluoroscopy", "113611": "Stationary Acquisition",
               "113612": "Stepping Acquisition", "113613": "Rotational Acquisition"}
PLANES = {"113622": "Single Plane", "113620": "Plane A (frontal)", "113621": "Plane B (lateral)"}


def _date(text):
    t = str(text or "")
    if len(t) >= 14 and t[:14].isdigit():
        return f"{t[0:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}:{t[12:14]}"
    return text or None


EXCEL_COLUMNS = ["evento", "fecha", "tipo", "modo", "protocolo", "plano", "angulo_primario", "angulo_secundario",
                 "kvp", "cu_mm", "hvl_mm_al", "sid_mm", "sisod_mm", "mesa_lateral_mm", "mesa_longitudinal_mm",
                 "mesa_altura_mm", "iso_x_mm", "iso_y_mm", "iso_z_mm", "campo_detector_mm", "origen_campo",
                 "ka_rp_mgy", "dap_gycm2", "CF", "T_mesa", "modo_T", "BSF", "f", "dosis_max_evento_mgy",
                 # Columnas adicionales de DermaDose, para rehacer la cuenta del máximo de cada evento.
                 "f_distancia", "distancia_foco_piel_mm", "area_campo_piel_cm2", "campo_rdsr_mm", "dosis_en_psd_mgy"]
EXCEL_LEGEND = [
    ("evento", "Número de orden del evento en el RDSR."),
    ("fecha", "Fecha y hora de inicio del evento."),
    ("tipo", "Tipo de evento DICOM (fluoroscopia o adquisición)."),
    ("modo", "fluoroscopia o adquisicion."),
    ("protocolo", "Protocolo de adquisición, si el RDSR lo declara (DermaDose no lo lee aún: vacío)."),
    ("plano", "Plano del equipo (Single Plane, Frontal, Lateral)."),
    ("angulo_primario", "Grados, convenio DICOM: + OAI (detector a la izquierda del paciente)."),
    ("angulo_secundario", "Grados, convenio DICOM: + craneal (detector hacia la cabeza)."),
    ("kvp", "Tensión del tubo (kV)."),
    ("cu_mm", "Filtro de cobre añadido (mm)."),
    ("hvl_mm_al", "Primera CHR (mm Al) del haz del evento en el modelo de DermaDose: espectro con los kV del evento, el Al fijo del perfil (más el Al que acompaña al Cu) y el Cu del evento. Es la CHR de los espectros con que se calculan el BSF, f y la mesa; no una medida. Vacía si el perfil no tiene conjunto de CHR."),
    ("sid_mm", "Distancia foco-detector (mm)."),
    ("sisod_mm", "Distancia foco-isocentro (mm)."),
    ("mesa_lateral_mm / mesa_longitudinal_mm / mesa_altura_mm",
     "Lecturas de mesa tal como las escribe el RDSR (DICOM 113752, 113751, 113753)."),
    ("iso_x_mm", "Isocentro sobre el tablero: hacia la izquierda del paciente desde el eje del tablero (mm)."),
    ("iso_y_mm", "Isocentro sobre el tablero: desde el borde de cabecera hacia los pies (mm)."),
    ("iso_z_mm", "Isocentro sobre el tablero: altura sobre la cara superior del tablero (mm)."),
    ("campo_detector_mm", "Campo usado en el cálculo, anchura x altura en el plano del detector (mm)."),
    ("origen_campo", "alto/ancho RDSR, o ajustado al área KAP/Ka,r cuando el RDSR declara un campo mayor."),
    ("ka_rp_mgy", "Kerma en el punto de referencia intervencionista (mGy)."),
    ("dap_gycm2", "Producto kerma-área (Gy·cm²)."),
    ("CF", "Factor de calibración del kerma del equipo (perfil)."),
    ("T_mesa", "Transmisión de mesa y colchoneta en el punto del máximo del evento (1 si el haz no la cruza)."),
    ("modo_T", "mesa: el rayo que llega al máximo cruza el tablero; sin_mesa: no lo cruza."),
    ("BSF", "Factor de retrodispersión en el punto del máximo."),
    ("f", "Cociente de coeficientes de absorción agua/aire (μen/ρ) en el punto del máximo."),
    ("dosis_max_evento_mgy", "Dosis máxima en piel de ese evento por sí solo (mGy)."),
    ("f_distancia", "(distancia foco-PRI / distancia foco-piel)² en el punto del máximo."),
    ("distancia_foco_piel_mm", "Distancia del foco al punto del máximo (mm)."),
    ("area_campo_piel_cm2", "Área del campo a la profundidad del punto del máximo (cm²), la que entra en el BSF."),
    ("campo_rdsr_mm", "Campo declarado en el RDSR antes de cualquier ajuste (mm)."),
    ("dosis_en_psd_mgy", "Contribución del evento a la dosis en el punto de la PSD global (mGy)."),
    ("Comprobación", "Sin núcleo de dispersión: dosis_max_evento = ka_rp · CF · f_distancia · T_mesa · BSF · f."),
]


def _num(x, scale=1., nd=None):
    if x is None:
        return None
    try:
        v = float(x)*scale
    except (TypeError, ValueError):
        return None
    return round(v, nd) if nd is not None else v


def _excel_rows(calculation: Calculation) -> list[list]:
    psd = {c.get("event_uid"): c for c in (calculation.summary.get("global_psd_event_contributions") or [])
           if isinstance(c, dict)}
    rows = []
    for idx, rep in enumerate(calculation.summary["events"], start=1):
        par = rep.get("event_parameters") or {}
        fac = rep.get("factors_at_maximum") or {}
        mesa = par.get("table_readings_mm") or {}
        iso = par.get("isocenter_on_tabletop") or {}
        mode = par.get("mode")
        tipo = EVENT_TYPES.get(str(mode), mode)
        modo = "fluoroscopia" if tipo == "Fluoroscopy" else ("adquisicion" if tipo else None)
        w, h = par.get("field_width_mm"), par.get("field_height_mm")
        scaled = par.get("field_scaled_to_kap") or {}
        declared = (scaled.get("declared_width_mm"), scaled.get("declared_height_mm")) if isinstance(scaled, dict) else (None, None)
        if declared[0] is None:
            declared = (w, h)
        source = par.get("field_size_source")
        origen = "ajustado a KAP/Ka,r" if source == "scaled_to_kap_over_ka_r" else ("alto/ancho RDSR" if w else source)
        c = psd.get(rep["event_uid"], {})
        rows.append([
            idx, _date(par.get("timestamp")), tipo, modo, None, PLANES.get(str(rep.get("plane")), rep.get("plane")),
            _num(par.get("primary_deg")), _num(par.get("secondary_deg")), _num(par.get("kvp")),
            _num(par.get("filtration_mm_cu")), _num(par.get("hvl_mm_al"), nd=2), _num(par.get("sid_mm"), nd=1), _num(par.get("sod_mm"), nd=1),
            _num(mesa.get("lateral")), _num(mesa.get("longitudinal")), _num(mesa.get("height")),
            _num(iso.get("left_mm"), nd=1), _num(iso.get("from_head_edge_mm"), nd=1), _num(iso.get("above_tabletop_mm"), nd=1),
            f"{w:.0f}x{h:.0f}" if w and h else None, origen,
            _num(rep.get("ka_r_gy"), 1e3, 4), _num(rep.get("kap_gy_m2"), 1e4, 5),
            _num(fac.get("cf"), nd=4), _num(fac.get("table_transmission"), nd=4),
            None if not fac else ("mesa" if fac.get("table_crossed") else "sin_mesa"),
            _num(fac.get("bsf"), nd=4), _num(fac.get("f_skin"), nd=4), _num(rep.get("maximum_gy"), 1e3, 4),
            _num(fac.get("inverse_square"), nd=4), _num(fac.get("source_to_skin_mm"), nd=1),
            _num(fac.get("field_area_at_skin_cm2"), nd=1),
            f"{declared[0]:.0f}x{declared[1]:.0f}" if declared[0] and declared[1] else None,
            _num(c.get("dose_at_global_psd_point_gy"), 1e3, 4)])
    return rows


def save_events_excel(calculation: Calculation, path: str | Path) -> Path:
    """eventos.xlsx: una fila por evento con las entradas y los factores aplicados en su máximo."""
    from dermadose.salida.xlsx import write_xlsx
    widths = [7, 19, 21, 12, 10, 12] + [10]*13 + [14, 20] + [11]*14
    legend = [[a, b] for a, b in EXCEL_LEGEND]
    return write_xlsx(path, [("eventos", EXCEL_COLUMNS, _excel_rows(calculation), widths),
                             ("leyenda", ["columna", "significado"], legend, [34, 110])])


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
    for old in ("resultados.json", "RESUMEN.md", "mapa_2d.png", "mapa_3d.png", "histograma_dosis_area.png") + (() if viewer else ("mapa_3d_interactivo.html",)):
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
    xlsx_path = save_events_excel(calculation, directory/"eventos.xlsx")
    files = {"summary": json_path, "numeric_map": raw_path, "events": csv_path, "events_excel": xlsx_path,
             "dose_area_csv": dah_path}
    if viewer:
        from dermadose.salida.interactive import save_interactive
        interactive_path = directory/"mapa_3d_interactivo.html"
        save_interactive(calculation, interactive_path)
        files["interactive_3d"] = interactive_path
    return {k: str(v) for k, v in files.items()}
