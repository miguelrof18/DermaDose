import os
import sys
from pathlib import Path

import pytest
pw = pytest.importorskip('playwright.sync_api')
from test_servidor import app
from dermadose.app.trabajos import Jobs
from dermadose.entrada.profile import GENERIC


@pytest.mark.interfaz
def test_select_batch_progress_and_partial_failure(app, tmp_path):
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, XRayRadiationDoseSRStorage
    for name in ('caso_uno', 'caso_dos'):
        folder = tmp_path / name; folder.mkdir()
        meta = FileMetaDataset(); meta.TransferSyntaxUID = ExplicitVRLittleEndian
        data = FileDataset(str(folder / 'dosis.dcm'), {}, file_meta=meta, preamble=b'\0' * 128)
        data.SOPClassUID = XRayRadiationDoseSRStorage
        data.StudyDate = '20250101'; data.save_as(folder / 'dosis.dcm')
        (folder / 'equipo.json').write_bytes(Path(GENERIC).read_bytes())
    app.jobs.close()
    def build(folder, output):
        code = "import time; time.sleep(1); " + ("print('ERROR CONTROLADO: Fallo sintético'); exit(2)" if folder.name == 'caso_dos' else "print('ok')")
        return [sys.executable, '-c', code]
    app.jobs = Jobs(build, lambda *_: None)
    app.preferences.update({'carpeta_casos': str(tmp_path)})
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.getenv('DERMADOSE_TEST_CHROME'))
        try:
            page = browser.new_page(viewport={'width':1440, 'height':1100})
            errors = []; page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{app.server_port}/#/casos')
            page.get_by_label('Seleccionar caso_uno', exact=True).check()
            page.get_by_label('Seleccionar caso_dos', exact=True).check()
            page.get_by_role('button', name='Calcular seleccionados (2)', exact=True).click()
            pw.expect(page.locator('#batch-status')).to_contain_text('2 de 2 finalizados', timeout=15000)
            pw.expect(page.locator('#batch-status')).to_contain_text('1 fallido')
            pw.expect(page.locator('#batch-jobs')).to_contain_text('Fallo sintético')
            assert len(app.jobs.list()) == 2
            if os.getenv('DERMADOSE_CAPTURAS'):
                capture = Path(os.environ['DERMADOSE_CAPTURAS']); capture.mkdir(parents=True, exist_ok=True)
                page.locator('#folder').evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                page.screenshot(path=str(capture / 'calculo_lote.png'))
            assert not errors
        finally:
            browser.close()


@pytest.mark.interfaz
def test_case_pages_keep_selection_and_search_accents(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    rows = [dict(id=f"Caso {i}", fecha="20250101", estado="listo",
                 procedimiento="Ablaci\u00f3n" if i == 100 else "Prueba")
            for i in range(101)]
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        try:
            page = browser.new_page(viewport={"width": 390, "height": 820})
            page.route("**/api/casos", lambda route: route.fulfill(json=rows))
            page.goto(f"http://127.0.0.1:{app.server_port}/#/casos")
            page.get_by_label("Seleccionar Caso 0", exact=True).check()
            page.locator("#case-next").click()
            pw.expect(page.locator("#case-rows tr")).to_have_count(1)
            page.locator("#case-search").fill("ablacion")
            pw.expect(page.locator("#case-rows")).to_contain_text("Caso 100")
            pw.expect(page.locator("#case-pages")).to_be_hidden()
            page.locator("#case-search").fill("")
            pw.expect(page.get_by_label("Seleccionar Caso 0", exact=True)).to_be_checked()
            assert page.locator("#case-panel .results-scroll").evaluate("el => el.scrollWidth <= el.clientWidth")
        finally:
            browser.close()
