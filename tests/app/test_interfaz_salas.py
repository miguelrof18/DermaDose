import os
import sys

import pytest

from dermadose.app.trabajos import Jobs

from test_salas import app, report, setup_workspace


pw = pytest.importorskip("playwright.sync_api")


@pytest.mark.interfaz
def test_room_import_shows_success_and_failure(app, tmp_path):
    _, incoming = setup_workspace(app, tmp_path)
    report(incoming / "valido.dcm", "Procedimiento válido")
    (incoming / "fallo.dcm").write_text("archivo ilegible")
    app.jobs.close()
    app.jobs = Jobs(build_command=lambda *_: [sys.executable, "-c", "pass"], publish_results=lambda *_: None)
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip("Chromium no está disponible: " + str(exc).splitlines()[0])
        try:
            page = browser.new_page(viewport={"width": 1200, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{app.server_port}/#/salas")
            page.get_by_role("button", name="Nueva sala", exact=True).click()
            page.get_by_label("Nombre de la sala", exact=True).fill("Hemodinámica 1")
            page.get_by_label("Perfil del equipo", exact=True).select_option("azurion_hemodinamica_1.json")
            page.get_by_label("Vigente desde", exact=True).fill("2026-01-01")
            page.get_by_label("Número de serie del angiógrafo", exact=True).fill("SALA-1")
            page.get_by_role("button", name="Guardar sala", exact=True).click()
            page.get_by_role("button", name="Importar RDSR", exact=True).click()
            page.route("**/api/sistema/seleccionar-carpeta",
                       lambda route: route.fulfill(json={"ruta": str(incoming)}))
            page.get_by_role("button", name="Seleccionar carpeta en Windows", exact=True).click()
            pw.expect(page.locator("#case-dialog [role=status]")).to_contain_text("1 listos · 1 para revisar")
            page.get_by_role("button", name="Importar procedimientos", exact=True).click()
            page.get_by_role("button", name="Calcular todos", exact=True).click()
            pw.expect(page.get_by_role("row", name="Procedimiento válido", exact=False)).to_contain_text("Calculado")
            pw.expect(page.get_by_role("row", name="fallo.dcm", exact=False)).to_contain_text("Para revisar")
            page.set_viewport_size({"width": 390, "height": 820})
            assert page.evaluate("document.documentElement.scrollWidth") == 390
            page.get_by_role("checkbox", name="Seleccionar Procedimiento válido", exact=True).check()
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Eliminar seleccionados", exact=True).click()
            pw.expect(page.get_by_role("checkbox", name="Seleccionar Procedimiento válido", exact=True)).to_have_count(0)
            assert not errors
        finally:
            browser.close()
