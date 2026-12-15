from contextlib import closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from threading import Thread

import numpy as np
import pytest

from test_servidor import app, request
from test_trabajos import wait_for
from dermadose.app.servicios import resultados
from dermadose.app.servicios.interactivo import AppSession
from dermadose.app.trabajos import Jobs
from dermadose.app.trabajos import JobConflict
from dermadose.salida.base_datos import _conectar


def seed(root, name, psd=1., mesh="m", patient="seudonimo"):
    folder = root / name
    result = folder / "resultados"
    audit = result / "auditoria"
    audit.mkdir(parents=True)
    (folder / "rdsr.dcm").write_bytes(b"entrada sintetica")
    (folder / "equipo.json").write_text('{}')
    (audit / "seleccion_entrada.json").write_text(json.dumps({
        "rdsr": str(folder / "rdsr.dcm"), "source_config": str(folder / "equipo.json"),
        "mesh_choice": "phantom", "mesh": "no-usada.stl"}))
    (audit / "configuracion_efectiva.json").write_text('{}')
    with gzip.open(audit / "resultados.json.gz", "wt") as stream:
        json.dump({"psd_point_gy": psd, "status": "investigacion"}, stream)
    (result / "mapa_3d_interactivo.html").write_text(
        '<html><body><a id="descargar-informe" href="informe.pdf">Informe</a>'
        '<script id="viewer-data" type="application/json">{}</script></body></html>')
    np.savez_compressed(result / "mapa_dosis.npz", dose_gy=np.array([psd, .5]),
                        patient_points_mm=np.array([[0, 0, 0], [1, 0, 0]]),
                        area_mm2=np.array([100, 100]), normals=np.array([[0, 1, 0], [0, 1, 0]]))
    with closing(_conectar(root / "dermadose.sqlite")) as db, db:
        db.execute("INSERT INTO casos(caso_id,carpeta,fecha_procedimiento,procedimiento,paciente_clave,"
                   "paciente_nombre_clave,malla_sha256,superficie,psd_gy,ka_r_gy) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (name, str(folder), "2026-12-01", "ICP", patient, patient, mesh, "Maniquí", psd, psd / 2))
    return folder


def post(app, route, payload):
    status, data = request(app, "POST", route, json.dumps(payload),
                           {"Content-Type": "application/json", "X-DermaDose": "1"})
    return status, json.loads(data)


def test_compare_and_related_patient_do_not_expose_keys(app, tmp_path):
    seed(tmp_path, "a", 0)
    seed(tmp_path, "b", 2)
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    status, result = post(app, "/api/resultados/comparar", {"ids": ["b", "a"]})
    assert status == 200 and result["referencia"] == "b"
    assert result["casos"][1]["diferencia_pct"]["psd_gy"] == -100
    assert "seudonimo" not in json.dumps(result)
    assert post(app, "/api/resultados/comparar", {"ids": ["a", "b"]})[1]["casos"][1]["diferencia_pct"]["psd_gy"] is None
    assert post(app, "/api/resultados/comparar", {"ids": ["a", "a"]})[0] == 400
    assert post(app, "/api/resultados/comparar", {"ids": ["a", "../b"]})[0] == 403
    assert request(app, "POST", "/api/resultados/comparar")[0] == 403
    detail = json.loads(request(app, "GET", "/api/resultados/a")[1])
    assert detail["procedimientos_paciente"] == 2 and "seudonimo" not in json.dumps(detail)


@pytest.mark.parametrize("same_mesh", [True, False])
def test_accumulation_uses_process_and_preserves_patient_privacy(app, tmp_path, same_mesh):
    seed(tmp_path, "a", 1)
    seed(tmp_path, "b", 2, mesh="m" if same_mesh else "otro")
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    before = (tmp_path / "dermadose.sqlite").read_bytes()
    assert post(app, "/api/resultados/a/acumulado", {"dias": 0})[0] == 400
    assert post(app, "/api/resultados/a/acumulado", {"dias": True})[0] == 400
    status, result = post(app, "/api/resultados/a/acumulado", {})
    assert status == 202
    job = wait_for(lambda: (j if (j := app.jobs.get(result["trabajo"]["id"]))["fin"] else None))
    assert job["estado"] == "terminado", app.jobs.log(job["id"], 0)
    status, raw = request(app, "GET", "/api/resultados/a/acumulado")
    assert status == 200
    summary = json.loads(raw)
    assert "paciente_clave" not in summary and "paciente_nombre_clave" not in summary and "carpeta" not in summary
    assert summary["mapas_sumados_cara_a_cara"] is same_mesh
    assert summary["psd_acumulada_gy"] == (3 if same_mesh else None)
    status, content = request(app, "GET", "/caso/a/informe-acumulado.html")
    assert status == 200
    report = content.decode("utf8")
    assert "Caso a" in report and "Caso b" in report
    assert "seudonimo" not in report and str(tmp_path) not in report
    assert ("cota superior" in report) is not same_mesh
    assert "Escopia (min)" in report and "PKA" in report
    assert summary["suma_psd_gy"] == 3
    assert (tmp_path / "dermadose.sqlite").read_bytes() == before


def test_accumulation_refuses_database_paths_outside_root(tmp_path):
    seed(tmp_path, "a")
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.execute("UPDATE casos SET carpeta = ?", (str(tmp_path.parent),))
    with pytest.raises(PermissionError):
        resultados.accumulation_options(tmp_path, "a", {})


def test_interactive_routes_and_embedded_policy(app, tmp_path):
    seed(tmp_path, "caso A")
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    status, result = post(app, "/api/resultados/caso%20A/interactivo", {})
    assert status == 200 and result["url"] == "/caso/caso%20A/interactivo/visor/0"
    status, raw = request(app, "GET", result["url"])
    assert status == 200
    html = raw.decode()
    assert 'fetch("/caso/caso%20A/interactivo/api/recalcular"' in html
    assert '"X-DermaDose": "1"' in html
    assert request(app, "POST", "/caso/caso%20A/interactivo/api/recalcular")[0] == 403
    assert post(app, "/caso/caso%20A/interactivo/api/recalcular", {"rotation_deg": 90})[0] == 400
    assert request(app, "GET", "/caso/caso%20A/interactivo/visor/99")[0] == 404
    assert json.loads(request(app, "GET", "/caso/caso%20A/interactivo/api/datos/0")[1])["state"]["current"] == 0


def test_position_recalculation_is_isolated_and_not_registered(tmp_path):
    folder = seed(tmp_path, "a")
    code = ("import pathlib,shutil,gzip,json,sys; p=pathlib.Path(sys.argv[1]); "
            "shutil.copytree(pathlib.Path(sys.argv[2])/'resultados',p,ignore=shutil.ignore_patterns('posiciones')); "
            "f=gzip.open(p/'auditoria'/'resultados.json.gz','wt'); json.dump({'psd_point_gy':.75},f);f.close()")
    def builder(case, output):
        return [sys.executable, "-c", code, str(output), str(case)]
    jobs = Jobs(builder)
    try:
        session = AppSession(tmp_path, "a", jobs, 1, [])
        originals = {p: sha256(p.read_bytes()).hexdigest() for p in (folder / "rdsr.dcm", folder / "equipo.json",
                     folder / "resultados" / "auditoria" / "resultados.json.gz", tmp_path / "dermadose.sqlite")}
        result = session.recalculate({"lateral_mm": 15, "rotation_deg": 5})
        assert result["number"] == 1 and result["psd_mgy"] == 750
        assert jobs.list()[0]["tipo"] == "recalcular_posicion"
        log = jobs.log(jobs.list()[0]["id"], 0)["lineas"][0]
        assert "--sin-base" in log and "--mesh icrp" in log
        assert all(sha256(p.read_bytes()).hexdigest() == digest for p, digest in originals.items())
        rows = resultados.positions(tmp_path, "a")
        assert rows[1]["diferencia_pct"] == -25
        assert "directory" not in rows[0]
    finally:
        jobs.close()


def test_cancelled_position_keeps_original_results_and_history(tmp_path):
    folder = seed(tmp_path, "a")
    jobs = Jobs(lambda *_: [sys.executable, "-c", "import time; print('Calculando 1/2',flush=True);time.sleep(20)"])
    errors = []
    try:
        session = AppSession(tmp_path, "a", jobs, 1, [])
        original = (session.positions / "historial.json").read_bytes()
        def recalculate():
            try:
                session.recalculate({"lateral_mm": 10})
            except RuntimeError as error:
                errors.append(str(error))
        thread = Thread(target=recalculate)
        thread.start()
        job = wait_for(lambda: jobs.list()[0] if jobs.list() else None)
        jobs.cancel(job["id"])
        thread.join(timeout=5)
        assert not thread.is_alive() and errors
        assert (session.positions / "historial.json").read_bytes() == original
        assert not (session.positions / "pos_01").exists()
    finally:
        jobs.close()


def test_changed_inputs_require_recalculating_original_case(tmp_path):
    folder = seed(tmp_path, "a")
    jobs = Jobs()
    try:
        session = AppSession(tmp_path, "a", jobs, 1, [])
        (folder / "equipo.json").write_text('{"modificado":true}')
        with pytest.raises(JobConflict, match="entradas han cambiado"):
            session.recalculate({})
        assert jobs.list() == []
    finally:
        jobs.close()
