import http.client
import json
from threading import Thread

import pytest

from dermadose.app.config_app import Preferences
from dermadose.app.servidor import AppServer


@pytest.fixture
def app(tmp_path):
    with AppServer(0, Preferences(tmp_path / "preferencias.json")) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=3)


def request(app, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", app.server_port, timeout=3)
    try:
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_startup_browse_and_persist(app, tmp_path):
    from urllib.parse import urlencode

    case_folder = tmp_path / "Casos Á"
    case_folder.mkdir()
    assert request(app, "GET", "/")[0] == 200
    assert request(app, "GET", "/app.js")[0] == 200
    assert json.loads(request(app, "GET", "/api/estado")[1])["carpeta_casos"] is None
    status, data = request(app, "GET", "/api/sistema/carpetas?" + urlencode({"ruta": str(tmp_path)}))
    assert status == 200 and json.loads(data)["carpetas"][0]["ruta"] == str(case_folder)
    body = json.dumps({"carpeta_casos": str(case_folder)})
    assert request(app, "PUT", "/api/preferencias", body,
                   {"Content-Type": "application/json", "X-DermaDose": "1"})[0] == 200
    assert Preferences(app.preferences.path).read()["carpeta_casos"] == str(case_folder)
    assert json.loads(request(app, "GET", "/api/estado")[1])["carpeta_casos"] == str(case_folder)


def test_refuses_external_host_and_unmarked_mutations(app):
    assert request(app, "GET", "/api/estado", headers={"Host": "externo.invalid"})[0] == 403
    assert request(app, "PUT", "/api/preferencias", "{}")[0] == 403
    assert request(app, "PUT", "/api/preferencias", "{}", {
        "X-DermaDose": "1", "Origin": "http://externo.invalid"})[0] == 403
    assert request(app, "GET", "/../config_app.py")[0] == 404
    assert request(app, "GET", "/api/sistema/carpetas?ruta=../")[0] == 400


def test_second_server_cannot_share_the_same_port(app):
    with pytest.raises(OSError):
        AppServer(app.server_port, app.preferences)


def test_browse_protected_entry_does_not_hide_siblings(tmp_path, monkeypatch):
    from os import scandir
    from dermadose.app import config_app

    visible = tmp_path / "Casos"
    visible.mkdir()
    with scandir(tmp_path) as directory:
        visible_entry = next(directory)

    class ProtectedEntry:
        def is_dir(self):
            raise PermissionError("Acceso denegado")

    from contextlib import nullcontext
    monkeypatch.setattr(config_app.os, "scandir", lambda _: nullcontext([ProtectedEntry(), visible_entry]))
    assert config_app.browse(str(tmp_path))["carpetas"] == [{"nombre": "Casos", "ruta": str(visible)}]
    assert config_app.browse("")["carpetas"][0]["nombre"] == "Carpeta personal"


def test_job_routes(app, tmp_path):
    import sys
    from dermadose.app.trabajos import Jobs
    from test_trabajos import wait_for

    app.jobs.close()
    app.jobs = Jobs(lambda *_: [sys.executable, "-c", "print('Calculando')"], lambda *_: None)
    folder = tmp_path / "caso"
    folder.mkdir()
    (tmp_path / "_dermadose_app").mkdir()
    job_id = app.jobs.add(folder, 1)["id"]
    def finished():
        job = json.loads(request(app, "GET", f"/api/trabajos/{job_id}")[1])
        return job if job["fin"] else None
    assert wait_for(finished)["estado"] == "terminado"
    assert "Calculando" in json.loads(request(app, "GET", f"/api/trabajos/{job_id}/log")[1])["lineas"]


def test_retired_case_routes_answer_not_found(app, tmp_path):
    (tmp_path / "caso").mkdir()
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    assert request(app, "GET", "/api/casos")[0] == 404
    assert request(app, "POST", "/api/casos/caso/calcular", headers={"X-DermaDose": "1"})[0] == 404
    assert request(app, "GET", "/api/casos/perfiles")[0] == 200       # lo usa Salas


def test_case_report_available_without_database_or_inputs(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    folder = tmp_path / "caso Á"
    folder.mkdir()
    route = "/caso/caso%20%C3%81/informe.pdf"
    assert request(app, "GET", route)[0] == 404
    results = folder / "resultados"
    results.mkdir()
    pdf = results / "informe_dosimetrico.pdf"
    pdf.write_bytes(b"%PDF-1.7")
    assert request(app, "GET", route) == (200, b"%PDF-1.7")
    pdf.unlink()
    assert request(app, "GET", route)[0] == 404


def test_results_filters_csv_and_case_files(app, tmp_path):
    from contextlib import closing

    from dermadose.salida.base_datos import _conectar

    app.preferences.update({"carpeta_casos": str(tmp_path)})
    assert json.loads(request(app, "GET", "/api/resultados")[1])["hay_base"] is False
    result = tmp_path / "caso A" / "resultados"
    result.mkdir(parents=True)
    (result / "resultados.json").write_text('{"status":"investigacion"}')
    (result / "informe_dosimetrico.pdf").write_bytes(b"%PDF-1.7")
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,fecha_procedimiento,procedimiento,psd_gy,seguimiento,paciente_clave)"
                       " VALUES(?,?,?,?,?,?)", [
                           ("caso A", "20261210", "ICP", 3.25, 1, "privada"),
                           ("caso B", "2026-11-20", "=ICP", 1.75, 0, "privada"),
                           ("caso C", "20261210", "TEER", .75, 0, "otra"),
                       ])
        db.execute("INSERT INTO eventos(caso_id,n,kvp) VALUES('caso A',1,80)")
    _, payload = request(app, "GET", "/api/resultados?procedimiento=icp&varios=1&orden=psd_gy&dir=asc")
    rows = json.loads(payload)
    assert rows["total"] == 2 and rows["resumen"]["mediana_psd"] == 2.5
    assert rows["filas"][0]["caso_id"] == "caso B" and "paciente_clave" not in rows["filas"][0]
    assert json.loads(request(app, "GET", "/api/resultados?desde=2026-12-01&seguimiento=1")[1])["total"] == 1
    assert request(app, "GET", "/api/resultados?orden=DROP")[0] == 400
    assert request(app, "GET", "/api/resultados?psd_min=nan")[0] == 400
    status, payload = request(app, "GET", "/api/resultados.csv?procedimiento=icp")
    text = payload.decode("utf-8-sig")
    assert status == 200 and payload.startswith(b"\xef\xbb\xbf") and "'=ICP" in text
    assert "3,25" in text and "privada" not in text and "TEER" not in text
    status, payload = request(app, "GET", "/api/resultados/caso%20A")
    assert status == 200 and json.loads(payload)["ficheros"] == ["informe.pdf"]
    assert request(app, "GET", "/caso/caso%20A/informe.pdf") == (200, b"%PDF-1.7")
    assert json.loads(request(app, "GET", "/api/resultados")[1])["filas"][0]["tiene_informe"] is True
    assert request(app, "GET", "/caso/%2e%2e/informe.pdf")[0] == 403
    external = tmp_path / "fuera.png"
    external.write_bytes(b"contenido externo")
    try:
        (result / "mapa_3d.png").symlink_to(external)
    except OSError:
        pytest.skip("Este sistema no permite crear enlaces simbólicos.")
    assert request(app, "GET", "/caso/caso%20A/figuras/mapa_3d.png")[0] == 403
    assert request(app, "POST", "/api/base/reconstruir")[0] == 403


def test_report_option_validation_and_calculation_command(app, tmp_path):
    from dermadose.app.servicios.casos import option_args

    assert "--informe" in option_args({"informe": True, "rapido": True})
    assert "--sin-informe" in option_args({"informe": False})
    with pytest.raises(ValueError):
        option_args({"informe": "false"})


def test_reopen_same_server_and_favicon(app, capsys):
    from dermadose.app.__main__ import main, revision

    app.revision = revision()
    args = ["--sin-navegador", "--puerto", str(app.server_port)]
    assert main(args) == 0
    assert "ya está en marcha" in capsys.readouterr().out
    assert request(app, "GET", "/favicon.ico") == (204, b"")
    app.revision = "anterior"
    with pytest.raises(SystemExit):
        main(args)
    assert "otra versión" in capsys.readouterr().err


def test_relevo_servidor_real(tmp_path, monkeypatch):
    from dermadose.app import __main__ as launch, relevo
    from unittest.mock import Mock

    monkeypatch.setattr(relevo, "config_path", lambda: tmp_path / "app.json")
    monkeypatch.setattr(launch.webbrowser, "open", Mock())
    prefs = Preferences(tmp_path / "preferencias.json")
    first = AppServer(0, prefs)
    port = first.server_port
    first.revision = "anterior"
    watch = relevo.Handover(first)

    def serve():
        with first:
            watch.start()
            try:
                first.serve_forever(poll_interval=.05)
            finally:
                watch.close()

    thread = Thread(target=serve, daemon=True)
    thread.start()
    try:
        assert request(first, "GET", "/api/estado")[0] == 200
        assert not relevo.request_handover(port, "otro", launch.revision())
        assert relevo.request_handover(port, "anterior", launch.revision())
        thread.join(timeout=5)
        assert not thread.is_alive()
        with AppServer(port, prefs) as second:
            assert not second.rooms_busy
    finally:
        if thread.is_alive():
            first.shutdown()
            thread.join(timeout=3)


def test_no_interrumpe_trabajos(app, monkeypatch):
    from dermadose.app import relevo
    monkeypatch.setattr(app.jobs, "list", lambda: [{"estado": "ejecutando"}])
    assert not relevo._idle(app)
    assert not app.jobs.closed and not app.rooms.stopping.is_set()


def test_version_antigua_sin_relevo_no_espera(app, monkeypatch):
    from dermadose.app import __main__ as launch
    from unittest.mock import Mock
    browser = Mock()
    monkeypatch.setattr(launch.webbrowser, "open", browser)
    assert launch.main(["--puerto", str(app.server_port)]) == 0
    browser.assert_called_once_with(f"http://127.0.0.1:{app.server_port}/")
