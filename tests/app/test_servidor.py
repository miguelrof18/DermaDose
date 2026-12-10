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
