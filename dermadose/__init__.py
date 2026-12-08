"""DermaDose: dosis de entrada en piel en procedimientos intervencionistas.

Calculador determinista de investigación; ningún resultado es clínicamente validado.

Organización del paquete:
    entrada/    lectura del RDSR, datos ausentes, perfil de equipo y configuración interna
    haz/        calidad del haz, factores de retrodispersión y conversión, mesa y núcleo
    geometria/  geometría del haz, trazado de rayos, sistemas de referencia y colocación
    calculo/    motor de dosis y métricas de superficie
    salida/     informes, mapas y visor interactivo
    estudios/   validación, sensibilidad, incertidumbre, convergencia y datos sintéticos
    data/       tablas dosimétricas, perfil genérico, maniquíes y plantilla del visor

Órdenes de uso habitual:
    python -m dermadose ...                orden general (demo, compare, ...)
    python -m dermadose.caso CARPETA       calcular un caso
    python -m dermadose.lote CARPETAS      calcular varios casos
    python -m dermadose.perfil PERFIL      comprobar o caracterizar un perfil de equipo
    python -m dermadose.calibrar_mesa ...  medir los movimientos de la mesa
    python -m dermadose.informe RESULTADOS rehacer el informe PDF de un caso
"""
from pathlib import Path

__version__ = "0.17.0"

DATA_DIR = Path(__file__).resolve().parent/"data"
