"""Mismo caso y desplazamiento cero por CLI y por la cola de la aplicación."""

from hashlib import sha256
import json

import pytest

from test_registered_geometry import case
from dermadose.caso import main
from dermadose.app.servicios.interactivo import AppSession
from dermadose.app.trabajos import Jobs
from dermadose.salida.archivos import leer_resultados, cargar_mapa
import numpy as np


def test_zero_offset_via_application_equals_cli_and_keeps_inputs(tmp_path):
    folder = tmp_path / "sintetico"
    folder.mkdir()
    data, _ = case(folder)
    (folder / "registro_tc.json").write_text(json.dumps(data["patient"].pop("ct_registration")))
    (folder / "equipo.json").write_text(json.dumps(data))
    assert main([str(folder), "--mesh", "patient", "--visor", "--rapido", "--sin-base"]) == 0
    original = leer_resultados(folder / "resultados")
    inputs = {path: sha256(path.read_bytes()).hexdigest() for path in folder.iterdir() if path.is_file()}
    jobs = Jobs()
    try:
        session = AppSession(tmp_path, folder.name, jobs, 1, [])
        position = session.recalculate({"lateral_mm": 0, "longitudinal_mm": 0, "rotation_deg": 0})
        variant = session.directory(position["number"])
        actual = leer_resultados(variant)
        assert actual["psd_point_gy"] == pytest.approx(original["psd_point_gy"], rel=0, abs=1e-14)
        np.testing.assert_array_equal(cargar_mapa(variant)["dose_gy"], cargar_mapa(folder / "resultados")["dose_gy"])
        assert all(sha256(path.read_bytes()).hexdigest() == digest for path, digest in inputs.items())
        assert not (tmp_path / "dermadose.sqlite").exists()
    finally:
        jobs.close()
