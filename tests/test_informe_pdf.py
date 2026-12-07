"""Informe dosimétrico en PDF: se genera al calcular un caso y resume los umbrales."""
import json
from pathlib import Path

import pytest

from dermadose.salida import informe_pdf as ip


def _caso(psd, ka=0.5):
    return {"psd": psd, "ka_r": ka}


@pytest.mark.parametrize("psd, ka, alerta, texto", [
    (0.47, 0.54, False, "no se esperan"),
    (2.4, 2.0, True, "umbral de eritema"),
    (3.3, 3.8, True, "nivel de seguimiento"),
    (1.5, 5.2, True, "nivel de seguimiento"),
])
def test_valoracion_por_umbrales(psd, ka, alerta, texto):
    frase, accion, aviso = ip._valoracion(_caso(psd, ka))
    assert aviso is alerta and texto in accion
    assert f"{psd*0.5:.1f}".replace(".", ",") in frase


def test_numeros_con_coma_y_sin_dato():
    assert ip._num(3.2753) == "3,28"
    assert ip._num(285.8, 1, "Gy·cm²") == "285,8 Gy·cm²"
    assert ip._num(None) == "no disponible"


def test_informe_de_un_calculo(tmp_path):
    """El cálculo de la demo deja informe_dosimetrico.pdf de dos hojas A4."""
    from dermadose.cli import main
    out = tmp_path/"demo"
    assert main(["demo", "--out", str(out), "--stage", "skin_dose"]) == 0
    pdfs = list(out.rglob("informe_dosimetrico.pdf"))
    assert pdfs, "no se generó el informe"
    data = pdfs[0].read_bytes()
    assert data.startswith(b"%PDF") and b"/Count 2" in data
