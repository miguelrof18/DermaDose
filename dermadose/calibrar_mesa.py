"""Medir la matriz de movimientos de la mesa a partir de un RDSR (ver docs/sistemas_de_referencia.md).

    python -m dermadose.calibrar_mesa serie.dcm --perfil equipos/azurion_hemodinamica_1.json \\
        --movimiento 4:izquierda:100 --movimiento 5:arriba --movimiento 6:cabecera:150 --out perfil_medido.json
"""
from dermadose.geometria.table_calibration import main

if __name__ == "__main__":
    raise SystemExit(main())
