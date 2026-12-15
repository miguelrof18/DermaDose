from dermadose.app.servicios.casos import rooms_root
"""Consultas por identidad en el listado general y antes de paginar una sala."""
import json

from dermadose.salida.base_datos import clave_paciente
from test_salas import api, app, report, setup_room, setup_workspace


def identified(path, patient, title):
    ds = report(path, title)
    ds.PatientID = patient
    ds.save_as(path)


def test_patient_lookup(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    patient = "00123-Ab"
    key = clave_paciente(patient)
    for name, value in [("uno", patient), ("dos", patient + "0")]:
        (root / name).mkdir()
        identified(root / name / "rdsr.dcm", value, "Coronaria")
        identified(incoming / (name + ".dcm"), value, name)
    route = "/api/salas/" + setup_room(app)
    api(app, "POST", route + "/pausar", {})
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    api(app, "POST", route + "/importar", {"token": preview["token"]}, 202)
    for query in [patient, key.upper(), " " + patient + " "]:
        cases = api(app, "POST", "/api/casos/buscar", {"buscar": query})
        assert [c["id"] for c in cases if c["coincidencia_paciente"]] == ["uno"]
        room = api(app, "POST", route + "?estado=importado", {"buscar": query})
        assert room["total_filtrado"] == 1
        assert room["procedimientos"][0]["descripcion"] == "uno"
        assert patient not in json.dumps([cases, room]) and key not in json.dumps([cases, room])
    assert not api(app, "POST", route + "?desde=2026-12-01", {"buscar": patient})["total_filtrado"]
    assert not api(app, "POST", route, {"buscar": "00123-A"})["total_filtrado"]
    with app.rooms.connect(rooms_root()) as con:
        con.execute("DROP TABLE claves_busqueda")
    assert api(app, "POST", route, {"buscar": key})["total_filtrado"] == 1
    assert api(app, "POST", route, {"buscar": "UNo"})["total_filtrado"] == 1
    assert api(app, "GET", route)["total_filtrado"] == 2


def test_filter_before_pagination(app, tmp_path):
    root, incoming = setup_workspace(app, tmp_path)
    room = setup_room(app)
    route = "/api/salas/" + room
    api(app, "POST", route + "/pausar", {})
    identified(incoming / "first.dcm", "P-00089", "Primer caso")
    preview = api(app, "POST", route + "/vista-previa", {"ruta": str(incoming)})
    api(app, "POST", route + "/importar", {"token": preview["token"]}, 202)
    with app.rooms.connect(rooms_root()) as con:
        con.executemany("""INSERT INTO procedimientos
            (id, sala, estado, mensaje, ruta, fecha, descripcion, n_eventos)
            VALUES (?, ?, 'revisar', '', '', '2026-12-01', 'Otro', 0)""",
            [(str(n), room) for n in range(55)])
    first = api(app, "GET", route)
    assert len(first["procedimientos"]) == 50 and first["total_filtrado"] == 56
    match = api(app, "POST", route, {"buscar": "P-00089"})
    assert match["total_filtrado"] == 1
    assert match["procedimientos"][0]["descripcion"] == "Primer caso"


def test_busqueda_resultados_y_csv(app, tmp_path):
    from contextlib import closing
    from dermadose.salida.base_datos import _conectar
    from test_servidor import request
    from test_salas import HEADERS

    root, _ = setup_workspace(app, tmp_path)
    patient = "00123-Ab"
    key = clave_paciente(patient)
    with closing(_conectar(root / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,procedimiento,paciente_clave,sala,psd_gy,fecha_procedimiento)"
                       " VALUES(?,?,?,?,?,?)", [
                           ("uno", "ICP", key, "A", 1.1, "2026-01-01"),
                           ("dos", "ICP", key, "B", 2.2, "2026-02-01"),
                           ("tres", "TAVI", clave_paciente(patient + "0"), "A", 3.3, "2026-03-01")])
    for term in (patient, key.upper(), "icp"):
        result = api(app, "POST", "/api/resultados", {"buscar": term})
        assert result["total"] == 2 and result["resumen"]["max_psd"] == 2.2
        assert sum(count for _, count in result["meses"]) == 2
        assert key not in json.dumps(result) and patient not in json.dumps(result)
        status, content = request(app, "POST", "/api/resultados.csv?sala=A",
                                  json.dumps({"buscar": term}), HEADERS)
        assert status == 200 and b"uno;" in content and len(content.splitlines()) == 2
        assert key.encode() not in content and patient.encode() not in content
    assert api(app, "POST", "/api/resultados", {"buscar": "trES"})["total"] == 1
    assert api(app, "GET", "/api/resultados")["total"] == 3
