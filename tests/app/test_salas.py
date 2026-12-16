from dermadose.app.servicios.casos import rooms_root
import json
from pathlib import Path
import sys
import time

from pydicom import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, XRayRadiationDoseSRStorage, generate_uid

from dermadose.app.servicios.salas import MARKER, Rooms
from dermadose.app.trabajos import Jobs

from test_servidor import app, request


HEADERS = {"Content-Type": "application/json", "X-DermaDose": "1"}
PROFILE = "azurion_hemodinamica_1.json"


def api(app, method, path, body=None, status=200):
    response, payload = request(app, method, path, json.dumps(body) if body is not None else None, HEADERS)
    assert response == status, payload
    return json.loads(payload)


def report(path, description, serial="SALA-1", day="20261120", study=None, event=None):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    data = FileDataset(path, {}, file_meta=meta, preamble=b"\0" * 128)
    data.SOPClassUID = XRayRadiationDoseSRStorage
    data.SOPInstanceUID = generate_uid()
    data.StudyInstanceUID = study or generate_uid()
    data.StudyDescription = description
    data.StudyDate = day
    data.DeviceSerialNumber = serial

    def node(code, **attributes):
        item = Dataset()
        name = Dataset()
        name.CodingSchemeDesignator = "DCM"
        name.CodeValue = code
        item.ConceptNameCodeSequence = [name]
        for key, value in attributes.items():
            setattr(item, key, value)
        return item

    data.ContentSequence = [
        node("113706", ContentSequence=[node("113769", UID=event or generate_uid())])
    ]
    data.save_as(path)
    return data


def setup_workspace(app, tmp_path):
    root, incoming = tmp_path / "workspace", tmp_path / "pacs"
    root.mkdir()
    incoming.mkdir()
    app.preferences.update({"carpeta_casos": str(root)})
    return root, incoming


def setup_room(app, name="Hemodinámica 1", since="2026-01-01", serial="SALA-1"):
    return api(app, "POST", "/api/salas", {
        "nombre": name, "configuracion": {
            "perfil": PROFILE, "desde": since, "serie": serial, "opciones": {"informe": False}
        }
    }, 201)["id"]


def wait_counts(app, route, expected):
    for _ in range(120):
        detail = api(app, "GET", route)
        if all(detail["recuentos"].get(key, 0) == value for key, value in expected.items()):
            return detail
        time.sleep(.1)
    raise AssertionError(detail["recuentos"])


def test_rooms_import_version_errors_and_restart(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    app.jobs.close()
    calls = []

    def builder(case, output):
        calls.append(case)
        from pydicom import dcmread
        fail = dcmread(case / "rdsr.dcm").StudyDescription == "fallo"
        return [sys.executable, "-c", "raise SystemExit(2)" if fail else "pass"]

    app.jobs = Jobs(build_command=builder, publish_results=lambda *_: None)
    identifier = setup_room(app)
    route = "/api/salas/" + identifier
    api(app, "POST", route + "/pausar", {})
    nested = incoming / "exportacion"
    nested.mkdir()
    report(nested / "primero", "válido", day="20261010")
    report(incoming / "segundo.dcm", "fallo")
    report(incoming / "tercero.dcm", "otro válido")
    report(incoming / "otra-sala.dcm", "equipo distinto", serial="OTRA")
    (incoming / "corrupto.dcm").write_text("no DICOM")
    (incoming / "nota.txt").write_text("no es un informe")
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    assert preview["recuentos"] == {"pendiente": 3, "revisar": 2}
    assert preview["omitidos"] == 1
    api(app, "POST", route + "/importar", {"token": preview["token"], "calcular": True}, 202)
    api(app, "PUT", route, {"nombre": "Hemodinámica principal", "configuracion": {
        "perfil": PROFILE, "desde": "2026-11-01", "serie": "SALA-1", "opciones": {"informe": True}
    }})
    # El gestor reconstruye la cola desde disco y respeta la pausa.
    app.rooms.stop()
    app.rooms.join()
    app.rooms = Rooms(app)
    assert api(app, "GET", route)["recuentos"]["pendiente"] == 3
    assert calls == []
    saved_report = nested / "primero"
    original = saved_report.read_bytes()
    saved_report.unlink()
    api(app, "POST", route + "/reanudar", {})
    detail = wait_counts(app, route, {"terminado": 2, "error": 1, "revisar": 2})
    assert len(calls) == 3
    assert all(json.loads((case / "_dermadose_app.json").read_text()) == {"informe": False} for case in calls)
    assert all((case / MARKER).is_file() for case in calls)
    from dermadose.app.trabajos import command
    assert all(not (case / "equipo.json").exists() for case in calls)
    config_paths = []
    for case in calls:
        args = command(case, case / "resultados")
        config_paths.append(Path(args[args.index("--config") + 1]))
    assert len(set(config_paths)) == 1
    assert config_paths[0].is_file() and config_paths[0].is_relative_to(rooms_root() / "_salas")

    assert api(app, "GET", "/api/casos") == []
    failed = next(row for row in detail["procedimientos"] if row["estado"] == "error")
    api(app, "POST", route + "/" + failed["id"] + "/reintentar", {}, 202)
    wait_counts(app, route, {"error": 1, "pendiente": 0, "calculando": 0})
    saved_report.write_bytes(original)
    duplicate = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    assert duplicate["recuentos"] == {"duplicado": 3, "revisar": 2}
    api(app, "POST", route + "/importar", {"token": duplicate["token"]}, 202)
    assert api(app, "GET", route)["recuentos"]["revisar"] == 2
    assert api(app, "DELETE", route, {})["archivada"]
    assert api(app, "GET", route)["archivada"]
    assert api(app, "POST", route + "/reactivar", {}) == {}
    assert not api(app, "GET", route)["archivada"]
    assert len(list(rooms_root().glob("*/*/rdsr.dcm"))) == 3


def test_overlapping_reports_and_missing_identity(app, tmp_path):
    _, incoming = setup_workspace(app, tmp_path)
    route = "/api/salas/" + setup_room(app)
    event = generate_uid()
    report(incoming / "uno.dcm", "uno", event=event)
    report(incoming / "dos.dcm", "dos", event=event)
    report(incoming / "tres.dcm", "tres", serial="")
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    assert preview["recuentos"] == {"revisar": 2, "pendiente": 1}
    api(app, "POST", route + "/pausar", {})
    api(app, "POST", route + "/importar", {"token": preview["token"], "calcular": True}, 202)
    api(app, "DELETE", route, {}, status=409)
    api(app, "POST", route + "/cancelar-pendientes", {})
    assert api(app, "DELETE", route, {})["archivada"]
    empty = "/api/salas/" + setup_room(app, "Arritmias 1")
    assert api(app, "DELETE", empty, {}) == {"archivada": False}
    api(app, "GET", empty, status=404)

def test_import_without_running_calculate_only_new_and_remove(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    identifier = setup_room(app)
    route = "/api/salas/" + identifier
    api(app, "POST", route + "/pausar", {})
    report(incoming / "nuevo.dcm", "nuevo")
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    result = api(app, "POST", route + "/importar", {"token": preview["token"]}, 202)
    assert result["importado"] == 1
    detail = api(app, "GET", route)
    case_id = detail["procedimientos"][0]["id"]
    assert detail["procedimientos"][0]["intento"] == 0
    assert api(app, "POST", route + "/calcular-todos", {}, 202)["encolados"] == 1
    assert api(app, "POST", route + "/calcular-todos", {}, 202)["encolados"] == 0
    api(app, "POST", route + "/eliminar-procedimientos", {"ids": [case_id]}, 409)
    api(app, "POST", route + "/" + case_id + "/cancelar", {})
    assert api(app, "POST", route + "/calcular-todos", {}, 202)["encolados"] == 0
    target = rooms_root() / "Hemodinámica 1" / "nuevo"
    retained = target / "rdsr.dcm"
    assert retained.is_file()
    assert api(app, "POST", route + "/eliminar-procedimientos", {"ids": [case_id]})["eliminados"] == 1
    assert not target.exists()
    assert not retained.exists()
    assert (incoming / "nuevo.dcm").is_file()
    assert api(app, "GET", route)["total_filtrado"] == 0


def test_individual_calculation_is_queued_only_once(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    route = "/api/salas/" + setup_room(app)
    api(app, "POST", route + "/pausar", {})
    report(incoming / "individual.dcm", "individual")
    report(incoming / "otro.dcm", "otro")
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    api(app, "POST", route + "/importar", {"token": preview["token"]}, 202)
    detail = api(app, "GET", route)
    case_id = detail["procedimientos"][0]["id"]
    assert api(app, "POST", route + "/" + case_id + "/calcular", {}, 202)["encolados"] == 1
    api(app, "POST", route + "/" + case_id + "/calcular", {}, 409)
    counts = api(app, "GET", route)["recuentos"]
    assert counts["pendiente"] == 1 and counts["importado"] == 1


def test_identificador_es_la_carpeta_de_la_exportacion(tmp_path):
    from dermadose.app.servicios.salas import case_folder_name, folder_of
    export = tmp_path / "PACS"
    assert case_folder_name(export, export / "PROC_0457" / "rdsr.dcm") == "PROC_0457"
    assert case_folder_name(export, export / "IM0001.dcm") == "IM0001"          # suelto en la raíz: el archivo
    assert case_folder_name(export, export / "a*b?" / "x.dcm") == "a_b_"
    assert case_folder_name(export, export / "CON" / "x.dcm") == "proc_CON"
    assert case_folder_name(export, export / "_oculta" / "x.dcm") == "proc_oculta"
    assert folder_of({"id": "ab" * 16, "carpeta": None}) == "sala-" + "ab" * 16      # importados antes
    assert folder_of({"id": "ab" * 16, "carpeta": "PROC_1"}) == "PROC_1"


def test_procedimientos_de_sala_en_su_carpeta(tmp_path):
    """Los procedimientos de una sala viven en salas/<sala>/<identificador> y se encuentran por su identificador."""
    from dermadose.app.servicios import casos
    from dermadose.app.servicios.salas import room_dir
    root = rooms_root()
    (rooms_root() / "_salas").mkdir()
    case = room_dir(root, "Hemodinámica 1") / "PROC_0457"
    case.mkdir(parents=True)
    assert case.parent.name == "Hemodinámica 1" and case.parent.parent == root
    assert casos.resolve_case(root, "PROC_0457") == case
    assert casos.working_root(case) == root
    (root / "suelto").mkdir()
    assert casos.working_root(root / "suelto") == root and casos.resolve_case(root, "suelto") == root / "suelto"
    assert room_dir(root, 'Sala: "A"').name == "Sala_ _A_"


def test_procedure_before_first_configuration_uses_the_oldest():
    from dermadose.app.servicios.salas import identify
    versions = [{"id": "nueva", "desde": "2026-12-16", "serie": "", "estacion": ""},
                {"id": "antigua", "desde": "2025-06-01", "serie": "", "estacion": ""}]
    base = {"uid": "1.2.3", "n_eventos": 1, "series": set(), "estaciones": set(), "dispositivos": set()}
    assert identify({**base, "fecha": "2018-09-18"}, versions) == ("antigua", "")
    assert identify({**base, "fecha": "2025-07-01"}, versions)[0] == "antigua"
    assert identify({**base, "fecha": "2026-12-20"}, versions)[0] == "nueva"
    assert identify({**base, "fecha": "2018-09-18"}, [])[0] is None

def test_profile_notice_is_set_on_change_and_dismissed(tmp_path):
    import sqlite3
    from dermadose.app.servicios.salas import Rooms
    rooms = Rooms.__new__(Rooms)
    from threading import RLock
    rooms.lock, rooms.roots = RLock(), {}
    with rooms.connect(tmp_path) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 5
        con.execute("INSERT INTO salas(id,nombre,aviso_perfil) VALUES ('s','Hemo 1','2026-12-16T16:40')")
    assert rooms.dismiss_profile_notice(tmp_path, "s") == {}
    with rooms.connect(tmp_path) as con:
        assert con.execute("SELECT aviso_perfil FROM salas").fetchone()[0] is None
