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


def test_cases_and_job_routes(app, tmp_path):
    from pathlib import Path
    import sys
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, XRayRadiationDoseSRStorage
    from dermadose.app.trabajos import Jobs

    app.jobs.close()
    app.jobs = Jobs(lambda *_: [sys.executable, "-c", "print('Calculando')"], lambda *_: None)
    folder = tmp_path / "caso"
    folder.mkdir()
    (tmp_path / "_dermadose_app").mkdir()
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    assert json.loads(request(app, "GET", "/api/casos")[1])[0]["estado"] == "incompleto"
    assert request(app, "POST", "/api/casos/caso/calcular", headers={"X-DermaDose": "1"})[0] == 422
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    data = FileDataset(str(folder / "dosis.dcm"), {}, file_meta=meta, preamble=b"\0" * 128)
    data.SOPClassUID = XRayRadiationDoseSRStorage
    data.StudyDate = "20261210"
    data.StudyDescription = "Tórax"
    data.save_as(folder / "dosis.dcm")
    from dermadose.entrada.profile import GENERIC
    (folder / "equipo.json").write_bytes(Path(GENERIC).read_bytes())
    status, payload = request(app, "GET", "/api/casos")
    assert status == 200 and json.loads(payload) == [{
        "id": "caso", "estado": "listo", "motivo": "", "fecha": "20261210", "procedimiento": "Tórax",
        "tiene_informe": False,
    }]
    assert request(app, "POST", "/api/casos/%2e%2e/calcular", headers={"X-DermaDose": "1"})[0] == 403

    accepted, payload = request(app, "POST", "/api/casos/caso/calcular", headers={"X-DermaDose": "1"})
    assert accepted == 202
    job_id = json.loads(payload)["trabajo"]["id"]
    from test_trabajos import wait_for
    def finished():
        job = json.loads(request(app, "GET", f"/api/trabajos/{job_id}")[1])
        return job if job["fin"] else None
    assert wait_for(finished)["estado"] == "terminado"
    assert "Calculando" in json.loads(request(app, "GET", f"/api/trabajos/{job_id}/log")[1])["lineas"]


def test_new_case_edit_and_check(app, tmp_path):
    from pathlib import Path
    import base64
    import sys

    from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, XRayRadiationDoseSRStorage
    from dermadose.app.trabajos import Jobs

    app.jobs.close()
    app.jobs = Jobs(lambda *_: [sys.executable, "-c", "print('Preparación terminada')"])
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    source = tmp_path / "origen.dcm"
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    data = FileDataset(str(source), {}, file_meta=meta, preamble=b"\0" * 128)
    data.SOPClassUID = XRayRadiationDoseSRStorage
    data.Manufacturer = "Philips"
    data.StudyDescription = "Tórax"
    event = Dataset()
    event.ConceptNameCodeSequence = [Dataset()]
    event.ConceptNameCodeSequence[0].CodingSchemeDesignator = "DCM"
    event.ConceptNameCodeSequence[0].CodeValue = "113706"
    data.ContentSequence = [event]
    data.save_as(source)
    raw = source.read_bytes()
    headers = {"Content-Type": "application/json", "X-DermaDose": "1"}

    def send(method, route, payload):
        code, result = request(app, method, route, json.dumps(payload), headers)
        return code, json.loads(result)

    b64 = base64.b64encode(raw).decode()
    assert send("POST", "/api/casos/resumir-rdsr", {"rdsr": b64})[1]["eventos"] == 1
    body = {"nombre": "caso", "perfil": "perfil_generico.json", "rdsr": b64, "datos_informe": {"edad": "58"}}
    assert send("POST", "/api/casos", {**body, "rdsr": "eA=="})[0] == 400
    assert not (tmp_path / "caso").exists()
    status, detail = send("POST", "/api/casos", body)
    assert status == 201 and detail["datos_informe"]["edad"] == 58
    from dermadose.app.trabajos import command
    folder = tmp_path / "caso"
    assert detail["perfil_asignado"] == "perfil_generico.json"
    assert not (folder / "perfil_generico.json").exists()
    arguments = command(folder, folder / "resultados")
    config = Path(arguments[arguments.index("--config") + 1])
    assert config.is_file() and config.parents[2].samefile(tmp_path / "_perfiles_casos")
    status, changed = send("POST", "/api/casos/caso/ficheros", {"perfil": "azurion_hemodinamica_1.json"})
    assert status == 200 and changed["perfil_asignado"] == "azurion_hemodinamica_1.json"
    assert not (folder / "azurion_hemodinamica_1.json").exists()
    assert config.is_file()

    assert send("POST", "/api/casos", body)[0] == 409
    route = "/api/casos/caso"
    assert send("PUT", route + "/datos", {"peso": "72.5"})[1]["datos_informe"] == {"peso": 72.5}
    assert send("PUT", route + "/opciones", {"giro_deg": "4", "visor": False})[0] == 200
    assert send("PUT", route + "/opciones", {"salida": "otro"})[0] == 400
    status, result = send("POST", route + "/comprobar", {})
    assert status == 202
    job_id = result["trabajo"]["id"]
    from test_trabajos import wait_for
    assert wait_for(lambda: app.jobs.get(job_id)["fin"])
    assert app.jobs.get(job_id)["estado"] == "terminado"
    assert app.jobs.get(job_id)["tipo"] == "comprobar"
    assert "--prepare-only" in app.jobs.log(job_id, 0)["lineas"][0]
    assert not (tmp_path / "caso" / "resultados").exists()
    assert source.read_bytes() == raw


def test_table_fields_come_from_case_profile_and_update_engine_inputs(tmp_path):
    import shutil
    from dermadose.app.servicios import casos
    from dermadose.entrada.profile import to_internal

    folder = tmp_path / "caso"
    folder.mkdir()
    original = casos.offered_profiles()["azurion_hemodinamica_1.json"]
    profile = folder / original.name
    shutil.copyfile(original, profile)
    mesa, factors = casos.case_equipment(folder)
    assert mesa["ancho_tablero_mm"] == 500
    assert mesa["espesor_carbono_mm"] == 4
    assert mesa["espesor_colchoneta_mm"] == 65
    assert mesa["densidad_tablero_g_cm3"] == 1.78
    assert factors["cf"] == 1
    assert factors["efectivo"] in {"spectral", "benmakhlouf_2011"}

    before = profile.read_bytes()
    with pytest.raises(ValueError):
        casos.save_table(folder, {"densidad_tablero_g_cm3": -1})
    assert profile.read_bytes() == before
    cambios = {"ancho_tablero_mm": "520", "espesor_colchoneta_mm": "70",
               "densidad_colchoneta_g_cm3": ".06", "modelo": "delorenzo"}
    detail = casos.save_table(folder, cambios)
    internal = to_internal(casos.read_object(profile), folder)
    assert internal["geometry"]["table_calibration"]["width_mm"] == 520
    assert internal["geometry"]["table_calibration"]["radimetrics"]["other_readings_mm"]["anchura_del_colchon"] == 70
    assert internal["table_attenuation"]["model"] == "delorenzo_2018"
    assert detail["mesa"]["densidad_colchoneta_g_cm3"] == .06
    assert casos.case_equipment(folder)[0]["modelo"] == "delorenzo"
    casos.save_table(folder, {"modelo": "chr"})
    internal = to_internal(casos.read_object(profile), folder)
    assert internal["table_attenuation"]["mattress"]["density_g_cm3"] == .06
    assert original.read_bytes() == before


def test_case_report_available_without_database_or_inputs(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    folder = tmp_path / "caso Á"
    folder.mkdir()
    route = "/caso/caso%20%C3%81/informe.pdf"
    assert json.loads(request(app, "GET", "/api/casos")[1])[0]["tiene_informe"] is False
    assert request(app, "GET", route)[0] == 404
    results = folder / "resultados"
    results.mkdir()
    pdf = results / "informe_dosimetrico.pdf"
    pdf.write_bytes(b"%PDF-1.7")
    assert json.loads(request(app, "GET", "/api/casos")[1])[0]["tiene_informe"] is True
    assert request(app, "GET", route) == (200, b"%PDF-1.7")
    pdf.unlink()
    assert json.loads(request(app, "GET", "/api/casos")[1])[0]["tiene_informe"] is False


def test_case_report_refuses_external_files(tmp_path):
    from dermadose.app.servicios.casos import has_report

    folder = tmp_path / "caso"
    results = folder / "resultados"
    results.mkdir(parents=True)
    external = tmp_path / "external.pdf"
    external.write_bytes(b"%PDF-1.7")
    try:
        (results / "informe_dosimetrico.pdf").symlink_to(external)
    except OSError:
        pytest.skip("Este sistema no permite crear enlaces simbólicos.")
    assert has_report(folder) is False


def test_results_filters_csv_and_case_files(app, tmp_path):
    from contextlib import closing

    from dermadose.salida.base_datos import _conectar

    app.preferences.update({"carpeta_casos": str(tmp_path)})
    assert json.loads(request(app, "GET", "/api/resultados")[1])["hay_base"] is False
    result = tmp_path / "caso A" / "resultados"
    result.mkdir(parents=True)
    (result / "resultados.json").write_text('{"status":"investigacion"}')
    (result / "informe_dosimetrico.pdf").write_bytes(b"%PDF-1.7")
    (result / "configuracion_efectiva.json").write_text('{"modelo":"ensayo"}')
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,fecha_procedimiento,procedimiento,psd_gy,seguimiento,paciente_clave,"
                       "paciente_nombre_clave) VALUES(?,?,?,?,?,?,?)", [
                           ("caso A", "20261210", "ICP", 3.25, 1, "privada", "nombre-privado"),
                           ("caso B", "2026-11-20", "=ICP", 1.75, 0, "privada", "nombre-privado"),
                           ("caso C", "20261210", "TEER", .75, 0, "otra", "otro-nombre"),
                       ])
        db.execute("INSERT INTO eventos(caso_id,n,kvp) VALUES('caso A',1,80)")
    _, payload = request(app, "GET", "/api/resultados?procedimiento=icp&varios=1&orden=psd_gy&dir=asc")
    rows = json.loads(payload)
    assert rows["total"] == 2 and rows["resumen"]["mediana_psd"] == 2.5
    assert rows["histograma"] == [[1.5, 1], [3.0, 1]]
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
    assert json.loads(request(app, "GET", "/api/resultados/caso%20A/eventos")[1])[0]["kvp"] == 80
    assert json.loads(request(app, "GET", "/api/resultados")[1])["filas"][0]["tiene_informe"] is True
    assert json.loads(request(app, "GET", "/api/resultados/caso%20A/auditoria/configuracion_efectiva.json")[1])["modelo"] == "ensayo"
    assert request(app, "GET", "/api/resultados/caso%20A/auditoria/..%2Finforme_dosimetrico.pdf")[0] == 404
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


def test_batch_route_preflight_and_saved_options(app, tmp_path, monkeypatch):
    from dermadose.app.servicios import casos
    app.preferences.update({'carpeta_casos': str(tmp_path)})
    for name in ('uno', 'dos'):
        (tmp_path / name).mkdir()
    (tmp_path / 'uno' / '_dermadose_app.json').write_text('{"informe":false,"rapido":true}')
    (tmp_path / 'dos' / '_dermadose_app.json').write_text('{"informe":true,"rapido":false}')
    headers = {'Content-Type': 'application/json', 'X-DermaDose': '1'}
    captured = []
    monkeypatch.setattr(app.jobs, 'add_batch', lambda batch, parallel: captured.extend(batch) or [])
    monkeypatch.setattr(casos, 'inspect_case', lambda folder: {'estado':'incompleto' if folder.name == 'dos' else 'listo', 'motivo':'Falta RDSR'})
    body = json.dumps({'ids': ['uno','dos']})
    assert request(app, 'POST', '/api/casos/calcular-lote', body, headers)[0] == 422
    assert captured == []
    monkeypatch.setattr(casos, 'inspect_case', lambda folder: {'estado':'listo'})
    assert request(app, 'POST', '/api/casos/calcular-lote', body, headers)[0] == 202
    assert '--sin-informe' in captured[0][1] and '--rapido' in captured[0][1]
    assert '--informe' in captured[1][1] and '--rapido' not in captured[1][1]
    for ids in ([], ['uno','uno'], ['..'], [4]):
        assert request(app, 'POST', '/api/casos/calcular-lote', json.dumps({'ids':ids}), headers)[0] in (400,403)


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
