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
    (3.3, 3.8, True, "protocolo de seguimiento"),
    (1.5, 5.2, False, "no se esperan"),       # el seguimiento lo decide la PSD, no el Ka,r
])
def test_valoracion_por_umbrales(psd, ka, alerta, texto):
    frase, accion, aviso = ip._valoracion(_caso(psd, ka))
    assert aviso is alerta and texto in accion
    assert f"{psd:.2f}".replace(".", ",") in frase and "rango" not in frase


def test_numeros_con_coma_y_sin_dato():
    assert ip._num(3.2753) == "3,28"
    assert ip._num(285.8, 1, "Gy·cm²") == "285,8 Gy·cm²"
    assert ip._num(None) == "no disponible"


def test_informe_de_un_calculo(tmp_path):
    """El cálculo de la demo deja informe_dosimetrico.pdf de tres hojas A4."""
    from dermadose.cli import main
    out = tmp_path/"demo"
    assert main(["demo", "--out", str(out), "--stage", "skin_dose"]) == 0
    pdfs = list(out.rglob("informe_dosimetrico.pdf"))
    assert pdfs, "no se generó el informe"
    data = pdfs[0].read_bytes()
    assert data.startswith(b"%PDF") and b"/Count 3" in data


def test_localizacion_y_datos_del_rdsr(tmp_path):
    """El RDSR de la demo aporta los eventos; las imágenes y series salen de los eventos de adquisición."""
    from dermadose.cli import main
    out = tmp_path/"demo"
    assert main(["demo", "--out", str(out), "--stage", "skin_dose"]) == 0
    resultados = next(out.rglob("mapa_dosis.npz")).parent
    caso = ip.cargar_caso(resultados)
    assert caso["eventos"], "no se leyeron los eventos del RDSR"
    adq = [e for e in caso["eventos"] if not e["escopia"]]
    assert caso["series"] == len(adq)
    assert caso["localizacion"] is None          # superficie plana: sin localización anatómica


def test_datos_informe_json_completa_y_valida(tmp_path):
    caso = tmp_path/"caso"; res = caso/"resultados"; res.mkdir(parents=True)
    (caso/"datos_informe.json").write_text(json.dumps({"paciente": "NHC 1", "medico": "", "_ayuda": "x"}),
                                           encoding="utf-8")
    assert ip.leer_datos_informe(res) == {"paciente": "NHC 1"}
    (caso/"datos_informe.json").write_text(json.dumps({"paciente_id": "NHC 1"}), encoding="utf-8")
    with pytest.raises(ValueError, match="campos desconocidos"):
        ip.leer_datos_informe(res)


def test_malla_gruesa_se_cubre_entera():
    """En una malla de caras grandes (maniquí) cada cara se muestrea en varios puntos, no solo en su centroide."""
    import numpy as np
    V = np.array([[0, 0, 0], [40, 0, 0], [0, 0, 40], [40, 0, 40]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]])
    m = {"patient_points_mm": V[F].mean(1), "area_mm2": np.array([800.0, 800.0]), "vertices_mm": V, "faces": F}
    m = type("M", (dict,), {"files": property(lambda self: list(self))})(m)
    pts, cara = ip._muestras(m, 2.0)
    assert len(pts) > 500 and set(cara) == {0, 1}
    assert pts[:, 0].min() < 2 and pts[:, 0].max() > 38


def test_valoracion_dosis_muy_alta_y_sin_dosis(tmp_path):
    assert "2 a 3 semanas" in ip._valoracion({"psd": 11.0})[1]
    assert "no procede" not in ip._valoracion({"psd": 0.3})[1]


def test_leyenda_de_isodosis_solo_si_se_alcanzan():
    assert ip._texto_isodosis({"psd": 0.5}) == ""
    assert ip._texto_isodosis({"psd": 1.3}) == " Isodosis de 1 Gy (punteada)."
    assert ip._texto_isodosis({"psd": 3.2}) == " Isodosis de 1 Gy (punteada), 2 Gy (continua) y 3 Gy (discontinua)."
    assert "3 Gy" not in ip._texto_isodosis({"psd": 2.5}) and "2 Gy" in ip._texto_isodosis({"psd": 2.5})
    assert "3 Gy" in ip._texto_isodosis({"psd": 3.2})


def test_boton_del_visor_lleva_el_informe(tmp_path):
    visor = tmp_path/"mapa_3d_interactivo.html"
    visor.write_text('<a id="descargar-informe" class="download" href="informe_dosimetrico.pdf" download>x</a>',
                     encoding="utf-8")
    pdf = tmp_path/"informe_dosimetrico.pdf"
    pdf.write_bytes(b"%PDF-1.4 prueba")
    assert ip.incrustar_en_visor(visor, pdf)
    assert 'href="data:application/pdf;base64,' in visor.read_text(encoding="utf-8")
    assert ip.incrustar_en_visor(visor, pdf)               # rehacer el informe sustituye el anterior
    assert visor.read_text(encoding="utf-8").count("data:application/pdf") == 1


@pytest.mark.parametrize("texto, clave", [
    ("Coronariografía e intervencionismo coronario percutáneo", "icp"),
    ("ICP primaria", "icp"),
    ("Angioplastia coronaria con stent", "icp"),
    ("Coronariografía diagnóstica", "coronariografia"),
    ("CORONARIOGRAFIA", "coronariografia"),
    ("TAVI", None),
    (None, None),
])
def test_procedimiento_con_nrd(texto, clave):
    assert ip._tipo_nrd(texto) == clave


def test_hora_de_fin_y_logos():
    """La identificación lleva la hora de fin (último evento más su duración) y los logos se instalan con el paquete."""
    from datetime import datetime
    caso = {"rdsr": {}, "equipo": {}, "eventos": [
        {"t": datetime(2020, 1, 1, 10, 0), "duracion_s": 60},
        {"t": datetime(2020, 1, 1, 10, 30), "duracion_s": 150}]}
    campos = dict((k, v) for fila in ip._identificacion(caso, {}) for k, v, _ in fila)
    assert campos["Hora de inicio"] == "10:00" and campos["Hora de fin"] == "10:32"
    assert abs(sum(f for _, _, f in ip._identificacion(caso, {})[0]) - 1) < 1e-9
    assert (ip.LOGOS/"scs.png").is_file() and (ip.LOGOS/"valdecilla.png").is_file()
