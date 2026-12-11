import json
import os
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
from test_servidor import app
from dermadose.app.servicios import perfiles


@pytest.mark.interfaz
def test_duplicate_validate_edit_and_preserve_profile(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip("Instala Chromium para Playwright o indica DERMADOSE_TEST_CHROME: " + str(exc).splitlines()[0])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            errors, external = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            origin = f"http://127.0.0.1:{app.server_port}"
            page.on("request", lambda req: external.append(req.url) if req.url.startswith("http") and not req.url.startswith(origin + "/") else None)
            page.goto(origin + "/#/perfiles")
            row = page.locator("#profile-rows tr").filter(has_text="azurion_hemodinamica_1.json")
            row.get_by_role("button", name="Consultar", exact=True).click()
            pw.expect(page.locator("#profile-mode")).to_contain_text("Solo lectura")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_disabled()
            pw.expect(page.get_by_label("Nombre de la sala", exact=True)).to_be_disabled()
            pw.expect(page.locator("#profile-block-device details")).to_have_count(0)
            page.get_by_role("button", name="Crear copia editable", exact=True).click()
            page.get_by_label("Nombre del archivo", exact=True).fill("Sala prueba")
            page.locator("#case-dialog").get_by_role("button", name="Crear", exact=True).click()
            pw.expect(page.locator("#profile-mode")).to_contain_text("Biblioteca del servicio")
            path = tmp_path / "_perfiles" / "Sala prueba.json"
            before = path.read_bytes()
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            assert path.read_bytes() == before
            assert page.locator("#profile-block-patient").count() == 0
            assert page.locator("#pf-geometry-source_to_detector_mm").count() == 0
            assert page.locator("#pf-geometry-source_to_isocenter_mm").count() == 0
            assert page.locator("#profile-block-geometry img").evaluate("async img => { await img.decode(); return img.naturalWidth; }") > 0
            page.get_by_label("Recorrido vertical positivo de la mesa", exact=True).select_option("down")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            assert json.loads(path.read_text(encoding="utf-8"))["table"]["readings_to_motion"]["value"][1][2] == 1
            density = page.get_by_label("Densidad del carbono (g/cm³)", exact=True)
            density.fill("")
            pw.expect(page.locator("#pf-table-tabletop-density_g_cm3 .profile-error")).to_contain_text("número")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_disabled()
            density.fill("1,80")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            saved = json.loads(path.read_text(encoding="utf-8"))
            assert saved["table"]["tabletop"]["density_g_cm3"]["value"] == 1.8
            assert saved["calibration"]["_nota"] == json.loads(before)["calibration"]["_nota"]
            assert saved["table"]["tabletop"]["density_g_cm3"]["source"] == json.loads(before)["table"]["tabletop"]["density_g_cm3"]["source"]
            page.get_by_label("Tipo de calibración", exact=True).select_option("table")
            calibration = page.locator("#pf-calibration-cf")
            calibration.get_by_label("Tensión (kV), fila 1", exact=True).fill("70")
            calibration.get_by_label("Tensión (kV), fila 2", exact=True).fill("100")
            calibration.get_by_label("Factor de calibración, fila 1", exact=True).fill("1,02")
            calibration.get_by_label("Factor de calibración, fila 2", exact=True).fill("1,05")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            assert json.loads(path.read_text(encoding="utf-8"))["calibration"]["cf"] == [{"kvp": 70, "cf": 1.02}, {"kvp": 100, "cf": 1.05}]
            chr_panel = page.locator("#profile-chr")
            pw.expect(chr_panel.locator("summary").first).to_be_visible()
            pw.expect(chr_panel.locator("#pf-beam-hvl_measured")).to_be_hidden()
            chr_panel.locator("summary").first.click()
            hvl = page.locator("#pf-beam-hvl_measured")
            old_count = hvl.locator("tbody tr").count()
            hvl.get_by_role("button", name="Añadir fila", exact=True).click()
            pw.expect(hvl.locator("tbody tr")).to_have_count(old_count + 1)
            hvl.get_by_role("button", name=f"Quitar fila {old_count+1}", exact=True).click()
            pw.expect(hvl.locator("tbody tr")).to_have_count(old_count)
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            # Confirmar la protección frente a cambios sin guardar.
            page.get_by_label("Nombre de la sala", exact=True).fill("Cambio pendiente")
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("header").get_by_role("link", name="Resultados", exact=True).click()
            pw.expect(page.locator("#profile-editor")).to_be_visible()
            pw.expect(page.get_by_label("Nombre de la sala", exact=True)).to_have_value("Cambio pendiente")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Recargar del disco", exact=True).click()
            pw.expect(page.get_by_label("Nombre de la sala", exact=True)).to_have_value("Azurion Hemodinámica 1")
            if os.getenv("DERMADOSE_CAPTURAS"):
                capture = Path(os.environ["DERMADOSE_CAPTURAS"])
                capture.mkdir(parents=True, exist_ok=True)
                page.locator("#folder").evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                page.locator("#profile-index").get_by_role("button", name="Calibración", exact=False).click()
                page.screenshot(path=str(capture / "editor_perfiles.png"))
                page.get_by_role("button", name="Volver a perfiles", exact=True).click()
                pw.expect(page.locator("#profiles-list")).to_be_visible()
                page.locator("#folder").evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                page.screenshot(path=str(capture / "biblioteca_perfiles.png"))
            assert not errors, errors
            assert not external, external
        finally:
            browser.close()


@pytest.mark.interfaz
def test_template_import_rename_and_trash(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip("Instala Chromium para Playwright o indica DERMADOSE_TEST_CHROME: " + str(exc).splitlines()[0])
        try:
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{app.server_port}/#/perfiles")
            page.get_by_role("button", name="Nuevo desde la plantilla", exact=True).click()
            page.get_by_label("Nombre del archivo", exact=True).fill("Nueva sala")
            page.locator("#case-dialog").get_by_role("button", name="Crear", exact=True).click()
            pw.expect(page.locator("#profile-mode")).to_contain_text("Biblioteca del servicio")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_disabled()
            filtration = page.locator("#pf-beam-fixed_filtration_mm_al")
            filtration.get_by_role("checkbox", name="No indicar", exact=True).uncheck()
            filtration.get_by_label("Filtración fija (mm Al)", exact=True).fill("3,1")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            page.get_by_role("button", name="Volver a perfiles", exact=True).click()
            page.get_by_role("button", name="Importar JSON", exact=True).click()
            data = perfiles.read(tmp_path, "distribuido/azurion_hemodinamica_1.json")["datos"]
            data["extends"] = "no-admitido.json"
            page.get_by_label("Nombre del archivo", exact=True).fill("Importado")
            page.get_by_label("Perfil JSON", exact=True).set_input_files({"name": "perfil.json", "mimeType": "application/json", "buffer": json.dumps(data).encode()})
            page.locator("#case-dialog").get_by_role("button", name="Importar", exact=True).click()
            pw.expect(page.locator("#case-dialog-error")).to_contain_text("extends")
            assert not (tmp_path / "_perfiles" / "Importado.json").exists()
            page.get_by_role("checkbox", name="Quitar la herencia extends del archivo importado", exact=True).check()
            page.locator("#case-dialog").get_by_role("button", name="Importar", exact=True).click()
            pw.expect(page.locator("#case-dialog")).not_to_be_visible()
            pw.expect(page.locator("#profile-editor")).to_be_visible()
            pw.expect(page.locator("#profile-mode")).to_contain_text("Biblioteca del servicio")
            assert "extends" not in json.loads((tmp_path / "_perfiles" / "Importado.json").read_text(encoding="utf-8"))
            page.get_by_role("button", name="Volver a perfiles", exact=True).click()
            row = page.locator("#profile-rows tr").filter(has_text="Importado.json")
            row.get_by_role("button", name="Renombrar", exact=True).click()
            page.get_by_label("Nombre del archivo", exact=True).fill("Renombrado")
            page.locator("#case-dialog").get_by_role("button", name="Renombrar", exact=True).click()
            renamed = page.locator("#profile-rows tr").filter(has_text="Renombrado.json")
            pw.expect(renamed).to_have_count(1)
            renamed.get_by_role("button", name="Editar", exact=True).click()
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#profile-editor").get_by_role("button", name="Mover a la papelera", exact=True).click()
            pw.expect(page.locator("#profiles-list")).to_be_visible()
            pw.expect(renamed).to_have_count(0)
            assert list((tmp_path / "_perfiles" / "_papelera").glob("*.json"))
        finally:
            browser.close()

@pytest.mark.interfaz
def test_case_profile_visibility_and_comparison(app, tmp_path):
    source = perfiles.path_for(tmp_path, 'distribuido/azurion_hemodinamica_1.json')
    case = tmp_path / 'caso_sintetico'
    case.mkdir()
    (case / 'equipo.json').write_bytes(source.read_bytes())
    app.preferences.update({'carpeta_casos': str(tmp_path)})
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.getenv('DERMADOSE_TEST_CHROME'))
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 1100})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{app.server_port}/#/perfiles')
            row = page.locator('#profile-rows tr').filter(has_text='Caso: caso_sintetico')
            pw.expect(row).to_have_count(1)
            row.get_by_role('button', name='Consultar', exact=True).click()
            pw.expect(page.get_by_role('button', name='Guardar perfil', exact=True)).to_be_disabled()
            page.get_by_role('button', name='Volver a perfiles', exact=True).click()
            row.get_by_role('button', name='Comparar', exact=True).click()
            page.get_by_label('Comparar con', exact=True).select_option('distribuido/azurion_hemodinamica_1.json')
            page.get_by_role('button', name='Mostrar diferencias', exact=True).click()
            pw.expect(page.locator('#case-dialog')).to_contain_text('Los perfiles tienen los mismos valores')
            page.get_by_label('Comparar con', exact=True).select_option('distribuido/azurion_hemodinamica_1_radimetrics.json')
            page.get_by_role('button', name='Mostrar diferencias', exact=True).click()
            pw.expect(page.locator('#case-dialog table')).to_be_visible()
            pw.expect(page.locator('#case-dialog table')).to_contain_text('Origen:')

            if os.getenv('DERMADOSE_CAPTURAS'):
                capture = Path(os.environ['DERMADOSE_CAPTURAS']); capture.mkdir(parents=True, exist_ok=True)
                page.locator('#folder').evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                page.screenshot(path=str(capture / 'comparacion_perfiles.png'))
            assert not errors
            assert (case / 'equipo.json').read_bytes() == source.read_bytes()
        finally:
            browser.close()
