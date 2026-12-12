"""Desplazamiento manual del paciente sobre el tablero y servidor del visor interactivo."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from dermadose.domain import InputError
from dermadose.geometria.reference_frames import ct_to_table
from dermadose.visor_servidor import make_handler, variant_argv

REGISTRATION = {"anchor_ct_lps_mm": [10., 140., 880.], "anchor_table_mm": [0., -39., 0.],
                "rotation_table_from_ct": np.eye(3).tolist()}


def test_zero_offset_leaves_the_registration_unchanged():
    base, _ = ct_to_table(REGISTRATION)
    same, evidence = ct_to_table({**REGISTRATION, "manual_offset": {"lateral_mm": 0, "longitudinal_mm": 0, "rotation_deg": 0}})
    assert np.array_equal(base, same) and "manual_offset" not in evidence


def test_shift_moves_the_patient_along_the_table():
    base, _ = ct_to_table(REGISTRATION)
    moved, evidence = ct_to_table({**REGISTRATION, "manual_offset": {"lateral_mm": 20, "longitudinal_mm": 50}})
    assert np.allclose(moved[:3, :3], base[:3, :3])
    assert np.allclose(moved[:3, 3] - base[:3, 3], [20., 0., 50.])          # +x_T izquierda, +z_T cabecera, altura igual
    assert evidence["manual_offset"]["longitudinal_mm"] == 50


def test_rotation_turns_about_the_anchor_and_keeps_the_height():
    turned, _ = ct_to_table({**REGISTRATION, "manual_offset": {"rotation_deg": 10}})
    anchor = np.r_[REGISTRATION["anchor_ct_lps_mm"], 1.]
    assert np.allclose((turned @ anchor)[:3], REGISTRATION["anchor_table_mm"])   # el anclaje no se mueve
    head = np.r_[np.add(REGISTRATION["anchor_ct_lps_mm"], [0., 0., 100.]), 1.]
    x, y, z = (turned @ head)[:3]
    assert x > 0 and y == pytest.approx(-39.) and z == pytest.approx(100*np.cos(np.radians(10)))


def test_offset_out_of_range_is_refused():
    with pytest.raises(InputError, match="rotation_deg"):
        ct_to_table({**REGISTRATION, "manual_offset": {"rotation_deg": 90}})


def test_variants_repeat_the_case_without_interactive_options():
    audit = {"source_config": "C:/p.json", "rdsr": "C:/c/r.dcm", "mesh_choice": "phantom", "mesh": "x.stl"}
    argv = variant_argv(["--interactive", "--open-viewer", "--visor-interactivo", "--config", "a.json",
                         "--espesor-colchoneta-mm", "30", "--puerto=8000", "--giro-deg", "3"], audit)
    assert argv == ["--espesor-colchoneta-mm", "30", "--config", "C:/p.json", "--rdsr", "C:/c/r.dcm", "--mesh", "icrp"]


def test_quick_results_skip_figures(tmp_path):
    from dermadose.cli import main as cli_main
    assert cli_main(["demo", "--model", "mesh", "--out", str(tmp_path/"demo")]) == 0
    from dermadose.cli import run
    demo = tmp_path / "demo"
    quick = tmp_path / "quick"
    run(demo / "rdsr_sintetico.dcm", demo / "equipo_sintetico.json", "skin_dose",
        quick, quiet=True, quick=True)
    for folder in (demo, quick):
        assert (folder / "mapa_dosis.npz").is_file()
        assert not list(folder.rglob("*.png"))
    assert not list(quick.rglob("*.pdf"))


class FakeSession:
    history = [{"number": 0, "offset": {}, "psd_mgy": 453.15}]

    def page(self, number):
        if number != 0:
            raise KeyError(number)
        return b"<html>visor</html>"

    def recalculate(self, offset):
        if offset.get("rotation_deg", 0) > 45:
            raise ValueError("fuera de rango")
        return {"number": 1, "offset": offset, "psd_mgy": 446.33}


def test_server_routes():
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(FakeSession()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert urllib.request.urlopen(url + "/visor/0").read() == b"<html>visor</html>"
        assert urllib.request.urlopen(url + "/").geturl().endswith("/visor/0")   # siempre la posición original
        post = lambda body: urllib.request.Request(url + "/api/recalcular", data=json.dumps(body).encode(),
                                                   headers={"Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(post({"longitudinal_mm": 50})).read())["psd_mgy"] == 446.33
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(post({"rotation_deg": 90}))
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url + "/visor/7")
        assert error.value.code == 404
    finally:
        server.shutdown()


def test_edit_panel_is_a_button_with_a_plan_view():
    from dermadose.visor_servidor import PANEL
    assert 'id="ed-open"' in PANEL and "Mover paciente" in PANEL and 'id="ed-plan"' in PANEL
    assert 'id="ed-panel" hidden' in PANEL          # el modo de edición empieza cerrado
    from importlib.resources import files
    template = files("dermadose").joinpath("data/visor_3d_template.html").read_text(encoding="utf-8")
    assert "window.dermadoseViewer" in template and "window.dermadosePlace" in template
