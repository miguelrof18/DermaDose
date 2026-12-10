"""Recorridos de la entrega 5 sin WebGL ni datos de pacientes."""

import json
import os
from pathlib import Path
import sys

import pytest

pw = pytest.importorskip("playwright.sync_api")
from test_servidor import app
from test_integracion_resultados import seed
from dermadose.app.trabajos import Jobs


@pytest.mark.interfaz
def test_compare_accumulate_and_move_patient(app, tmp_path):
    one = seed(tmp_path, "a", 1)
    seed(tmp_path, "b", 2)
    # El visor se sustituye por un objeto mínimo; el panel de fase 1 es el real.
    html = ('<html><body><a id="descargar-informe" href="informe.pdf">Informe</a>'
            '<div id="dose-map"></div><script id="viewer-data" type="application/json">{}</script>'
            '<script>window.dermadoseViewer={replaceData:()=>true};window.doseViewerReady=true;'
            'window.Plotly={addTraces:()=>Promise.resolve(),restyle:()=>{},relayout:()=>{}};'
            'document.getElementById("dose-map").on=()=>{};</script></body></html>')
    (one / "resultados" / "mapa_3d_interactivo.html").write_text(html)
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    app.jobs.close()
    code = ("import pathlib,shutil,gzip,json,sys; p=pathlib.Path(sys.argv[1]); "
            "shutil.copytree(pathlib.Path(sys.argv[2])/'resultados',p,ignore=shutil.ignore_patterns('posiciones','acumulado')); "
            "f=gzip.open(p/'auditoria'/'resultados.json.gz','wt'); json.dump({'psd_point_gy':.75},f);f.close()")
    app.jobs = Jobs(lambda folder, output: [sys.executable, "-c", code, str(output), str(folder)])
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip("Instala Chromium para Playwright o indica DERMADOSE_TEST_CHROME: " + str(exc).splitlines()[0])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors, external = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda req: external.append(req.url) if req.url.startswith("http") and
                    not req.url.startswith(f"http://127.0.0.1:{app.server_port}/") else None)
            page.goto(f"http://127.0.0.1:{app.server_port}/#/resultados")
            pw.expect(page.locator("#results-procedures")).to_have_count(0)
            pw.expect(page.get_by_role("heading", name="Dosis por tipo de procedimiento", exact=True)).to_have_count(0)
            page.get_by_role("checkbox", name="Comparar caso a", exact=True).check()
            page.get_by_role("checkbox", name="Comparar caso b", exact=True).check()
            page.get_by_role("button", name="Comparar (2/4)", exact=True).click()
            pw.expect(page.locator("#result-content")).to_contain_text("100 %")
            page.locator("#result-dialog").get_by_role("button", name="Cerrar", exact=True).click()
            page.locator("#results-table").get_by_role("button", name="a", exact=True).click()
            for name in ("Vistas", "Eventos", "Histograma", "Incertidumbre", "Auditoría"):
                pw.expect(page.locator("#result-tabs").get_by_role("button", name=name, exact=True)).to_have_count(0)
            page.get_by_role("button", name="Dosis acumulada", exact=True).click()
            page.get_by_role("button", name="Calcular dosis acumulada", exact=True).click()
            pw.expect(page.locator("#result-content")).to_contain_text("PSD acumulada (Gy)", timeout=15000)
            pw.expect(page.locator("#result-content")).to_contain_text("Mapas sumados cara a cara")
            page.get_by_role("button", name="Mapa 3D", exact=True).click()
            page.locator("#result-content").get_by_role("button", name="Mover paciente", exact=True).click()
            frame = page.frame_locator("#result-content iframe")
            frame.get_by_role("button", name="Mover paciente", exact=True).click()
            frame.locator("#ed-lateral_mm").fill("15")
            frame.get_by_role("button", name="Recalcular", exact=True).click()
            pw.expect(frame.locator("#ed-status")).to_contain_text("posición 1", timeout=15000)
            page.locator("#result-dialog").get_by_role("button", name="Cerrar", exact=True).click()
            page.locator("#results-table").get_by_role("button", name="a", exact=True).click()
            page.get_by_role("button", name="Posiciones", exact=True).click()
            pw.expect(page.locator("#result-content")).to_contain_text("-25")
            screenshots = os.getenv("DERMADOSE_CAPTURAS")
            if screenshots:
                path = Path(screenshots)
                path.mkdir(parents=True, exist_ok=True)
                page.locator("#result-dialog").screenshot(path=str(path / "posiciones.png"))
                page.get_by_role("button", name="Dosis acumulada", exact=True).click()
                pw.expect(page.locator("#result-content")).to_contain_text("PSD acumulada (Gy)")
                page.locator("#result-dialog").screenshot(path=str(path / "acumulado.png"))
            assert not errors, errors
            assert not external, external
        finally:
            browser.close()
