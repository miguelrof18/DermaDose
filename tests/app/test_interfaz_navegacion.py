import os

import pytest
from test_servidor import app

pw = pytest.importorskip("playwright.sync_api")


@pytest.mark.interfaz
def test_navigation(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        base = f"http://127.0.0.1:{app.server_port}/"
        for suffix in ("", "#/casos", "#/casos/antiguo"):
            page.goto(base + suffix)
            pw.expect(page).to_have_url(base + "#/salas")
            pw.expect(page.locator("header nav a")).to_have_text(["Salas", "Perfiles", "Resultados"])
            pw.expect(page.locator("#rooms-panel")).to_be_visible()
            pw.expect(page.locator("#case-panel")).to_have_count(0)
        page.locator('nav a[href="#/perfiles"]').click()
        pw.expect(page.locator("#profiles-panel")).to_be_visible()
        page.locator('nav a[href="#/resultados"]').click()
        page.get_by_role("link", name="Ir a Salas").click(timeout=6000)
        pw.expect(page.locator("#rooms-panel")).to_be_visible()
        assert not errors
        browser.close()
