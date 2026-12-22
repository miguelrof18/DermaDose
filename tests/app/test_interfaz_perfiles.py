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
            row = page.locator('#profile-rows tr[data-profile-id="distribuido/azurion_hemodinamica_1.json"]')
            row.get_by_role("button", name="Editar", exact=True).click()
            pw.expect(page.locator("#profile-mode")).to_contain_text("Puedes editar")
            page.get_by_label("Nombre de la sala", exact=True).fill("Sala de prueba")
            pw.expect(page.locator("#profile-block-device details")).to_have_count(0)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            assert page.url.endswith("distribuido%2Fazurion_hemodinamica_1.json")
            page.get_by_role("button", name="Crear copia editable", exact=True).click()
            page.get_by_label("Nombre del archivo", exact=True).fill("Sala prueba")
            page.get_by_role("button", name="Crear", exact=True).click()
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
            assert page.get_by_label("Tipo de calibración", exact=True).count() == 0
            assert page.locator("#pf-geometry-collimation").count() == 0
            calibration = page.locator("#pf-calibration-cf")
            calibration.get_by_label("Factor de calibración del kerma", exact=True).fill("1,02")
            pw.expect(page.get_by_role("button", name="Guardar perfil", exact=True)).to_be_enabled(timeout=10000)
            page.get_by_role("button", name="Guardar perfil", exact=True).click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            assert json.loads(path.read_text(encoding="utf-8"))["calibration"]["cf"] == 1.02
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
            # Wait for the hashchange confirmation before installing the next dialog handler.
            with page.expect_event("dialog"):
                page.locator("header").get_by_role("link", name="Resultados", exact=True).click()
            pw.expect(page.locator("#profile-editor")).to_be_visible()
            pw.expect(page.get_by_label("Nombre de la sala", exact=True)).to_have_value("Cambio pendiente")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Recargar del disco", exact=True).click()
            pw.expect(page.get_by_label("Nombre de la sala", exact=True)).to_have_value("Sala de prueba")
            if os.getenv("DERMADOSE_CAPTURAS"):
                capture = Path(os.environ["DERMADOSE_CAPTURAS"])
                capture.mkdir(parents=True, exist_ok=True)
                page.locator("#folder").evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                page.locator("#profile-index").get_by_role("button", name="Dosimetría", exact=False).click()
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
            row = page.locator('#profile-rows tr[data-profile-id="biblioteca/Importado.json"]')
            row.get_by_role("button", name="Renombrar", exact=True).click()
            page.get_by_label("Nombre del archivo", exact=True).fill("Renombrado")
            page.locator("#case-dialog").get_by_role("button", name="Renombrar", exact=True).click()
            renamed = page.locator('#profile-rows tr[data-profile-id="biblioteca/Renombrado.json"]')
            pw.expect(renamed).to_have_count(1)
            renamed.get_by_role("button", name="Editar", exact=True).click()
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#profile-editor").get_by_role("button", name="Eliminar", exact=True).click()
            pw.expect(page.locator("#profiles-list")).to_be_visible()
            pw.expect(renamed).to_have_count(0)
            assert list((tmp_path / "_perfiles" / "_papelera").glob("*.json"))
        finally:
            browser.close()

@pytest.mark.interfaz
def test_case_copy_is_not_listed_and_distributed_profile_can_be_hidden(app, tmp_path):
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
            row = page.locator('#profile-rows tr[data-profile-id="distribuido/azurion_hemodinamica_1.json"]')
            pw.expect(row).to_have_count(1)
            pw.expect(page.locator("#profile-rows tr").filter(has_text="caso_sintetico")).to_have_count(0)
            assert row.get_by_role("button", name="Comparar", exact=True).count() == 0
            assert row.get_by_role("link", name="Descargar", exact=True).count() == 0
            page.once("dialog", lambda dialog: dialog.accept())
            row.get_by_role("button", name="Eliminar", exact=True).click()
            pw.expect(row).to_have_count(0)
            pw.expect(page.get_by_role("button", name="Restaurar perfiles ocultos", exact=True)).to_have_count(0)
            assert not errors
            assert (case / 'equipo.json').read_bytes() == source.read_bytes()
        finally:
            browser.close()


@pytest.mark.interfaz
def test_ruler_calibration_and_profile_reload(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        try:
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{app.server_port}/#/perfiles/distribuido%2Fazurion_hemodinamica_1.json")
            panel = page.locator("#profile-block-geometry #table-calibration")
            pw.expect(page.locator("#profile-block-table #table-calibration")).to_have_count(0)
            pw.expect(panel.locator("svg").first).to_be_visible()
            pw.expect(panel.locator("svg")).to_have_count(3)
            fields = panel.locator("input")
            values = ["202,5", "694", "17,5", "88", "155", "887", "1000"]
            for i, value in enumerate(values):
                fields.nth(i).fill(value)
            apply = panel.get_by_role("button", name="Aplicar calibración")
            fields.nth(2).fill("501")
            apply.click()
            pw.expect(page.locator("#profile-save")).to_be_disabled()
            fields.nth(2).fill(values[2])
            apply.click()
            pw.expect(panel).to_contain_text("Lateral 508,5")
            page.locator("#profile-save").click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            record = perfiles.read(tmp_path, "distribuido/azurion_hemodinamica_1.json")
            ref = record["datos"]["table"]["reference"]
            assert ref["readings_mm"] == [88, 694, 887]
            assert ref["isocenter_on_table_mm"] == [-232.5, -155, -202.5]
            assert ref["beam_reference_mm"] == 1000
            page.reload()
            pw.expect(panel.locator("svg").first).to_be_visible()
            assert fields.evaluate_all("els => els.map(e => e.value)") == values
        finally:
            browser.close()


@pytest.mark.interfaz
def test_default_factors_section(app, tmp_path):
    """Plantilla sin caracterizar: el botón rellena los factores por defecto y la casilla los impone."""
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip("Instala Chromium para Playwright o indica DERMADOSE_TEST_CHROME: " + str(exc).splitlines()[0])
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            perfiles.create(tmp_path, {"nombre": "Sala nueva"})
            page.goto(f"http://127.0.0.1:{app.server_port}/#/perfiles/biblioteca%2FSala%20nueva.json")
            save = page.get_by_role("button", name="Guardar perfil", exact=True)
            pw.expect(save).to_be_disabled()                       # falta la filtración
            page.locator("#profile-index").get_by_role("button", name="Factores por defecto", exact=False).click()
            section = page.locator("#profile-block-default_factors")
            section.get_by_label("Transmisión de mesa y colchoneta por defecto", exact=True).fill("0,75")
            section.get_by_role("button", name="Rellenar con valores orientativos", exact=True).click()
            pw.expect(section.get_by_label("Transmisión de mesa y colchoneta por defecto", exact=True)).to_have_value("0,75")
            pw.expect(section.get_by_label("Factor de retrodispersión por defecto", exact=True)).to_have_value("1,47")
            pw.expect(save).to_be_enabled(timeout=10000)
            use = section.locator('[data-factor="cf"]')
            pw.expect(use).to_contain_text("Ahora manda el dato del perfil")
            pw.expect(section.locator('[data-factor="backscatter"]')).to_contain_text("no da la filtración fija")
            section.get_by_label("Usar siempre estos factores en lugar de los del perfil", exact=True).check()
            pw.expect(use).to_contain_text("Se usa en todos los eventos", timeout=10000)
            pw.expect(save).to_be_enabled(timeout=10000)
            if os.getenv("DERMADOSE_CAPTURAS"):
                Path(os.environ["DERMADOSE_CAPTURAS"]).mkdir(parents=True, exist_ok=True)
                page.locator("#folder").evaluate("el => { el.textContent = 'Carpeta de casos sintéticos'; }")
                section.scroll_into_view_if_needed()
                page.screenshot(path=str(Path(os.environ["DERMADOSE_CAPTURAS"]) / "factores_por_defecto.png"))
            save.click()
            pw.expect(page.locator("#profile-validation-state")).to_have_text("Perfil guardado.")
            stored = json.loads((tmp_path / "_perfiles" / "Sala nueva.json").read_text(encoding="utf-8"))["default_factors"]
            assert stored["always"] is True and stored["table_transmission"] == .75
            assert stored["backscatter"]["value"] == 1.47 and "Benmakhlouf" in stored["backscatter"]["source"]
            water = section.get_by_label("Conversión aire–agua por defecto", exact=True)
            water.fill("")
            pw.expect(page.locator("#pf-default_factors-water_air .profile-error")).to_contain_text("se dan juntas", timeout=10000)
            pw.expect(save).to_be_disabled()
            assert not errors, errors
        finally:
            browser.close()
