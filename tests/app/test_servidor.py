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
