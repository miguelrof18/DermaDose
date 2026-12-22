"""Campos del editor. El lector de perfiles sigue siendo la autoridad de validación."""

import json
from dermadose.entrada.default_factors import SUGGESTED
from .casos import BUILTIN_PROFILES

SECTIONS = {"device": "Equipo", "geometry": "Geometría", "beam": "Haz", "calibration": "Calibración",
            "table": "Mesa", "patient": "Paciente", "dosimetry": "Dosimetría",
            "default_factors": "Factores por defecto"}


def field(path, label, kind="number", unit="", optional=False, source=False, **kwargs):
    return dict(path=path, label=label, type=kind, unit=unit, optional=optional, source=source, **kwargs)


FIELDS = [
    field("device.name", "Nombre de la sala", "text"),
    field("device.manufacturer", "Fabricante", "text"), field("device.model", "Modelo", "text"),
    field("device.notes", "Notas del equipo", "text", optional=True),
    field("geometry.reference_point_from_isocenter_mm", "Punto de referencia desde el isocentro", unit="mm", source=True),
    field("geometry.field_size_at", "Plano del tamaño de campo", "select", choices={"detector": "Detector", "isocenter": "Isocentro"}),
    field("geometry.collimation", "Forma del colimador", "select", choices={"rectangular": "Rectangular", "circular": "Circular"}),
    field("geometry.angle_signs", "Convenio de signos de los ángulos", "angles"),
    field("geometry.source_to_isocenter_mm", "Distancia foco–isocentro", unit="mm", optional=True, source=True),
    field("geometry.source_to_detector_mm", "Distancia foco–detector", unit="mm", optional=True, source=True),
    field("beam.anode_angle_deg", "Ángulo del ánodo", unit="°", optional=True, source=True),
    field("beam.fixed_filtration_mm_al", "Filtración fija", unit="mm Al", optional=True, source=True),
    field("beam.al_with_cu_filter_mm", "Aluminio añadido con el filtro de cobre", unit="mm Al", source=True),
    field("beam.hvl_measured", "CHR medidas", "rows", optional=True,
          columns={"kvp": "Tensión (kV)", "cu_mm": "Cobre (mm)", "hvl_mm_al": "CHR (mm Al)"}),
    field("beam.spectral_dataset", "Tablas espectrales", "text", optional=True, readonly=True),
    field("calibration.cf", "Factor de calibración del kerma", "calibration", optional=True, source=True,
          columns={"kvp": "Tensión (kV)", "cf": "Factor de calibración"}),
    field("table.size_mm", "Dimensiones del tablero", "vector", unit="mm", source=True, labels=["Largo", "Ancho", "Espesor"]),
    field("table.readings_to_motion", "Matriz de movimientos de la mesa", "matrix", source=True,
          labels=["Lectura longitudinal", "Lectura lateral", "Altura"]),
    field("table.reference", "Referencia medida del isocentro", "reference", optional=True),
    field("table.tabletop.thickness_mm", "Espesor equivalente de carbono", unit="mm", optional=True, source=True),
    field("table.tabletop.density_g_cm3", "Densidad del carbono", unit="g/cm³", optional=True, source=True),
    field("table.mattress.thickness_mm", "Espesor de la colchoneta sin carga", unit="mm", source=True,
          toggle={"path": "table.mattress.attenuates", "label": "Considerarla en el modelo de atenuación",
                  "default": True}),
    field("table.mattress.density_g_cm3", "Densidad de la espuma sin comprimir", unit="g/cm³", optional=True, source=True),
    field("table.mattress.material", "Material de la colchoneta", "select", optional=True,
          choices={"polyurethane": "Poliuretano"}),
    field("table.transmission.model", "Modelo de transmisión", "select", source=True,
          choices={"chr": "Atenuación según la CHR", "delorenzo": "Ajuste de DeLorenzo"}),
    field("table.transmission.t0", "Transmisión medida T₀", optional=True, source=True),
    field("table.transmission.kvp", "Tensión de la medida de transmisión", unit="kV", optional=True, source=True),
    field("table.transmission.cu_mm", "Filtro de la medida de transmisión", unit="mm Cu", optional=True, source=True),
    field("patient.posture", "Postura si el RDSR no la indica", "select", optional=True, choices={
        "supine_head_first": "Supino, cabeza primero", "supine_feet_first": "Supino, pies primero",
        "prone_head_first": "Prono, cabeza primero", "prone_feet_first": "Prono, pies primero"}),
    field("patient.shoulders_from_head_edge_mm", "Hombros al borde de cabecera", unit="mm", optional=True, source=True),
    field("dosimetry.surface_factors", "Retrodispersión y conversión a agua", "select", optional=True,
          choices={"spectral": "Benmakhlouf ponderado por el espectro del haz",
                   "benmakhlouf_chr": "Benmakhlouf por CHR medida y tamaño de campo",
                   "benmakhlouf_2011": "Benmakhlouf: tablas publicadas por kV, Al y Cu (2011)"}),
    field("dosimetry.scatter_kernel", "Retrodispersión fuera del campo", "kernel", optional=True),
    field("default_factors.always", "Usar siempre estos factores en lugar de los del perfil", "boolean", optional=True),
    *(field(f"default_factors.{key}", label, "default", optional=True,
            suggested={"value": SUGGESTED[key][0], "source": SUGGESTED[key][1]})
      for key, label in (("cf", "Factor de calibración"), ("table_transmission", "Transmisión de mesa y colchoneta"),
                         ("backscatter", "Factor de retrodispersión"), ("water_air", "Conversión aire–agua"))),
]


def schema():
    template = json.loads((BUILTIN_PROFILES / "plantilla_equipo.json").read_text(encoding="utf-8-sig"))
    result = []
    for key, label in SECTIONS.items():
        fields = []
        for item in FIELDS:
            if not item["path"].startswith(key + "."):
                continue
            child = item["path"].split(".")[1]
            help_text = template.get(key, {}).get("_ayuda", {}).get(child, "")
            fields.append({**item, "help": help_text})
        result.append({"key": key, "label": label, "fields": fields})
    return {"sections": result}
