import os
import pytest
from test_busqueda import identified
from test_salas import api, app, setup_room, setup_workspace
from dermadose.salida.base_datos import clave_paciente

pw = pytest.importorskip("playwright.sync_api")


@pytest.mark.interfaz
def test_search_ui(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    for name in ("uno", "dos"):
        (root / name).mkdir()
        identified(root / name / "rdsr.dcm", "012-" + name, name)
        identified(incoming / (name + ".dcm"), "012-" + name, name)
    room = setup_room(app)
    route = "/api/salas/" + room
    api(app, "POST", route + "/pausar", {})
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    api(app, "POST", route + "/importar", {"token": preview["token"]}, 202)
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True, executable_path=os.getenv("DERMADOSE_TEST_CHROME"))
        except pw.Error as exc:
            pytest.skip(str(exc).splitlines()[0])
        page = browser.new_page()
        page.set_default_timeout(6000)
        urls = []
        page.on("request", lambda request: urls.append(request.url))
        for view, selector, target in [("casos", "#case-search", "#case-rows"), ("salas/" + room, "#room-search", "#rooms-content table")]:
            page.goto(f"http://127.0.0.1:{app.server_port}/#/" + view)
            field = page.locator(selector)
            for name, query in [("uno", "012-uno"), ("dos", clave_paciente("012-dos"))]:
                field.fill(query)
                pw.expect(page.locator(target).last).to_contain_text(name)
                pw.expect(page.locator(target).last).not_to_contain_text("dos" if name == "uno" else "uno")
            field.fill("")
            pw.expect(page.locator(target).last).to_contain_text("uno")
            pw.expect(page.locator(target).last).to_contain_text("dos")
        assert not any("012-uno" in u or clave_paciente("012-dos") in u for u in urls)
        browser.close()
