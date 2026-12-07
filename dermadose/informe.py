"""Generar el informe dosimétrico en PDF de un caso ya calculado.

    python -m dermadose.informe CARPETA_DEL_CASO/resultados [--rdsr RDSR.dcm] [--centro "Hospital ..."]

El cálculo de un caso (python -m dermadose.caso) ya lo genera al terminar.
"""
from dermadose.salida.informe_pdf import main

if __name__ == "__main__":
    raise SystemExit(main())
