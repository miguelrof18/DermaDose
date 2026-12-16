"""Visor 3D de un procedimiento de sala: descarga del informe y perfil de la sala para «Mover paciente»."""
import json
from uuid import uuid4

from dermadose.app.servicios import casos
from dermadose.app.servicios.interactivo import _assigned_profile
from dermadose.app.servicios.resultados import viewer_page


def test_viewer_report_link_points_to_the_app(tmp_path):
    viewer = tmp_path / "mapa_3d_interactivo.html"
    viewer.write_text('<a id="descargar-informe" class="download" href="data:application/pdf;base64,AAAA" download="x.pdf">PDF</a>')
    assert 'href="/caso/sala%3Aabc/interactivo/informe/0"' in viewer_page(viewer, "sala:abc").decode()
    (tmp_path / "informe_dosimetrico.pdf").write_bytes(b"%PDF")
    assert 'href="/caso/sala%3Aabc/informe.pdf?descargar=1"' in viewer_page(viewer, "sala:abc").decode()


def test_room_profile_is_accepted_outside_the_case(tmp_path, monkeypatch):
    rooms = tmp_path / "salas"
    monkeypatch.setenv("DERMADOSE_SALAS", str(rooms))
    version = uuid4()
    profile = rooms / "_salas" / version.hex / "equipo.json"
    profile.parent.mkdir(parents=True)
    profile.write_text("{}")
    case = rooms / "Hemo 1" / "proc"
    case.mkdir(parents=True)
    (case / "_dermadose_sala.json").write_text(json.dumps({"version": str(version)}))
    assert casos.working_root(case) == rooms.resolve()
    assert _assigned_profile(case, profile)
    other = tmp_path / "otro.json"
    other.write_text("{}")
    assert not _assigned_profile(case, other)
