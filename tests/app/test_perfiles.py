from copy import deepcopy
import json

import pytest

from test_servidor import app, request
from dermadose.app.servicios import perfiles
from dermadose.app.servicios.esquema_perfil import schema


SOURCE = "distribuido/azurion_hemodinamica_1.json"


def copy_profile(root, name="sala"):
    identifier = perfiles.create(root, {"nombre": name, "desde": SOURCE})["id"]
    return perfiles.read(root, identifier)


def test_schema_and_distributed_read_only(tmp_path):
    assert len(schema()["sections"]) == 8
    assert len(schema()["sections"][4]["fields"]) >= 9
    rows = perfiles.list_profiles(tmp_path)
    assert all(row["ubicacion"] == "distribuido" for row in rows)
    item = perfiles.read(tmp_path, SOURCE)
    assert item["solo_lectura"]
    assert not item["validacion"]["errores"]
    for action in (lambda: perfiles.trash(tmp_path, SOURCE, item["modificado"]),
                   lambda: perfiles.rename(tmp_path, SOURCE, "otro", item["modificado"])):
        with pytest.raises(PermissionError):
            action()
    from dermadose.app.servicios.casos import profile_source
    original = perfiles.path_for(tmp_path, SOURCE)
    before = original.read_bytes()
    item["datos"]["device"]["name"] = "Prueba de edición"
    saved = perfiles.save(tmp_path, SOURCE, item["datos"], item["modificado"])
    assert saved["id"] == SOURCE
    assert original.read_bytes() == before
    assert perfiles.read(tmp_path, SOURCE)["datos"]["device"]["name"] == "Prueba de edición"
    assert profile_source(original.name, tmp_path) == perfiles.path_for(tmp_path, SOURCE)
    assert sum(row["id"] == SOURCE for row in perfiles.list_profiles(tmp_path)) == 1



def test_no_change_is_byte_identical_and_notes_sources_survive(tmp_path):
    item = copy_profile(tmp_path)
    path = perfiles.path_for(tmp_path, item["id"])
    before = path.read_bytes()
    perfiles.save(tmp_path, item["id"], item["datos"], item["modificado"])
    assert path.read_bytes() == before
    assert not (tmp_path / "_perfiles" / "_historial").exists()
    data = deepcopy(item["datos"])
    data["device"]["name"] = "Nueva sala"
    data["device"]["_ayuda"] = {"name": "Ayuda que no debe perderse"}
    data["table"]["tabletop"]["_nota"] = "Nota del tablero"
    saved = perfiles.save(tmp_path, item["id"], data, item["modificado"])
    assert saved["datos"] == data
    assert saved["datos"]["table"]["tabletop"]["thickness_mm"]["source"] == item["datos"]["table"]["tabletop"]["thickness_mm"]["source"]
    assert list(json.loads(path.read_text(encoding="utf-8"))) == list(item["datos"])
    assert path.read_bytes().endswith(b"\n") and not path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert len(list((tmp_path / "_perfiles" / "_historial").glob("*.json"))) == 1
    assert perfiles.path_for(tmp_path, SOURCE).read_bytes() == before


def test_validation_never_characterizes_or_builds_tables(tmp_path, monkeypatch):
    from dermadose.entrada import profile
    from dermadose.haz import beam_characterization

    item = perfiles.read(tmp_path, SOURCE)
    data = deepcopy(item["datos"])
    data["beam"].pop("fixed_filtration_mm_al")
    def forbidden(*args, **kwargs):
        pytest.fail("La validación no puede ejecutar SpekPy ni generar tablas")
    monkeypatch.setattr(beam_characterization, "fitted_filtration", forbidden)
    monkeypatch.setattr(profile, "_spectral_dataset", forbidden)
    report = perfiles.validate(data, tmp_path)
    assert not report["errores"]
    assert any("provisional" in message for message in report["avisos"])
    assert report["chr"]
    assert "fixed_filtration_mm_al" not in data["beam"]


def test_missing_density_maps_to_field_and_cannot_save(tmp_path):
    item = copy_profile(tmp_path)
    path = perfiles.path_for(tmp_path, item["id"])
    before = path.read_bytes()
    data = deepcopy(item["datos"])
    del data["table"]["tabletop"]["density_g_cm3"]
    report = perfiles.validate(data, path.parent)
    assert report["errores"][0]["campo"] == "table.tabletop.density_g_cm3"
    with pytest.raises(perfiles.ProfileInvalid):
        perfiles.save(tmp_path, item["id"], data, item["modificado"])
    assert path.read_bytes() == before


def test_external_changes_before_and_during_validation_are_not_overwritten(tmp_path, monkeypatch):
    item = copy_profile(tmp_path)
    path = perfiles.path_for(tmp_path, item["id"])
    external = path.read_bytes() + b"\n"
    path.write_bytes(external)
    with pytest.raises(perfiles.ProfileConflict):
        perfiles.save(tmp_path, item["id"], item["datos"], item["modificado"])
    item = perfiles.read(tmp_path, item["id"])
    def validate_then_external(*args):
        path.write_bytes(external + b"\n")
        return {"errores": []}
    monkeypatch.setattr(perfiles, "validate", validate_then_external)
    with pytest.raises(perfiles.ProfileConflict):
        perfiles.save(tmp_path, item["id"], item["datos"], item["modificado"])
    assert path.read_bytes() == external + b"\n"


def test_history_limit_rename_and_trash_preserve_files(tmp_path, monkeypatch):
    item = copy_profile(tmp_path)
    monkeypatch.setattr(perfiles, "validate", lambda *_: {"errores": [], "avisos": [], "supuestos": [], "chr": []})
    for number in range(23):
        item["datos"]["device"]["name"] = f"Sala {number}"
        item = perfiles.save(tmp_path, item["id"], item["datos"], item["modificado"])
    assert len(list((tmp_path / "_perfiles" / "_historial").glob("*.json"))) == 20
    assert len(list((tmp_path / "_perfiles" / "_papelera").glob("*.json"))) == 3
    renamed = perfiles.rename(tmp_path, item["id"], "Sala nueva", item["modificado"])
    item = perfiles.read(tmp_path, renamed["id"])
    content = perfiles.path_for(tmp_path, item["id"]).read_bytes()
    perfiles.trash(tmp_path, item["id"], item["modificado"])
    assert any(p.read_bytes() == content for p in (tmp_path / "_perfiles" / "_papelera").glob("*.json"))
    assert not (tmp_path / "_perfiles" / "Sala nueva.json").exists()


def test_import_extends_and_paths_are_rejected(tmp_path):
    with pytest.raises(perfiles.ProfileInvalid):
        perfiles.create(tmp_path, {"nombre": "heredado", "datos": {"extends": "otro.json"}})
    assert not (tmp_path / "_perfiles" / "heredado.json").exists()
    for identifier in ("biblioteca/../fuera.json", "biblioteca/..", "biblioteca/C:\\fuera.json", "externo/a.json"):
        with pytest.raises(PermissionError):
            perfiles.path_for(tmp_path, identifier)
    with pytest.raises(ValueError):
        perfiles.create(tmp_path, {"nombre": "../fuera", "datos": {}})


def test_profile_api(app, tmp_path):
    app.preferences.update({"carpeta_casos": str(tmp_path)})
    headers = {"Content-Type": "application/json", "X-DermaDose": "1"}
    def send(method, route, data):
        status, raw = request(app, method, route, json.dumps(data), headers)
        return status, json.loads(raw)
    assert request(app, "GET", "/perfiles.js")[0] == 200
    assert len(json.loads(request(app, "GET", "/api/perfiles/esquema")[1])["sections"]) == 8
    assert request(app, "POST", "/api/perfiles")[0] == 403
    status, created = send("POST", "/api/perfiles", {"nombre": "sala", "desde": SOURCE})
    assert status == 201
    route = "/api/perfiles/biblioteca%2Fsala.json"
    item = json.loads(request(app, "GET", route)[1])
    assert send("PUT", route, {"datos": item["datos"], "modificado_al_abrir": "obsoleto"})[0] == 409
    data = deepcopy(item["datos"])
    data["table"]["tabletop"].pop("density_g_cm3")
    status, rejected = send("PUT", route, {"datos": data, "modificado_al_abrir": item["modificado"]})
    assert status == 422 and rejected["error"]["campo"] == "table.tabletop.density_g_cm3"
    assert send("POST", "/api/perfiles/validar", {"id": created["id"], "datos": item["datos"]})[0] == 200
    assert request(app, "GET", route + "/descargar")[0] == 200

def test_case_profiles_stay_available_without_appearing_in_catalog(tmp_path):
    folder = tmp_path / 'caso01'
    folder.mkdir()
    raw = perfiles.path_for(tmp_path, SOURCE).read_bytes()
    (folder / 'equipo.json').write_bytes(raw)
    (folder / 'datos_informe.json').write_text('{"nombre": "no es un perfil"}')
    (folder / 'metadata.json').write_text('{}')
    rows = [row for row in perfiles.list_profiles(tmp_path) if row['ubicacion'] == 'caso']
    assert not rows
    identifier = 'caso/caso01/equipo.json'
    item = perfiles.read(tmp_path, identifier)
    assert item['solo_lectura']
    with pytest.raises(PermissionError):
        perfiles.save(tmp_path, identifier, item['datos'], item['modificado'])
    with pytest.raises(PermissionError):
        perfiles.read(tmp_path, 'caso/caso01/datos_informe.json')
    duplicate = perfiles.create(tmp_path, {'nombre': 'copia', 'desde': identifier})
    assert perfiles.path_for(tmp_path, duplicate['id']).read_bytes() == raw
    assert (folder / 'equipo.json').read_bytes() == raw


def test_compare_reports_only_changed_values_and_sources(tmp_path):
    item = copy_profile(tmp_path)
    assert perfiles.compare(tmp_path, SOURCE, item['id']) == []
    data = deepcopy(item['datos'])
    data['device']['name'] = 'Otra sala'
    data['table']['tabletop']['thickness_mm']['source'] = 'medido'
    perfiles.save(tmp_path, item['id'], data, item['modificado'])
    differences = perfiles.compare(tmp_path, SOURCE, item['id'])
    assert {row['campo'] for row in differences} == {'device.name', 'table.tabletop.thickness_mm'}
    row = next(row for row in differences if row['campo'] == 'table.tabletop.thickness_mm')
    assert row['a']['valor'] == row['b']['valor']
    assert row['b']['origen'] == 'medido'


def test_compare_route(app, tmp_path):
    from urllib.parse import urlencode
    app.preferences.update({'carpeta_casos': str(tmp_path)})
    query = urlencode({'a': SOURCE, 'b': SOURCE})
    status, raw = request(app, 'GET', '/api/perfiles/comparar?' + query)
    assert status == 200 and json.loads(raw) == []


def test_library_profile_copies_independent_tables(tmp_path):
    from dermadose.app.servicios.casos import independent_profile, offered_profiles
    item = copy_profile(tmp_path)
    source = perfiles.path_for(tmp_path, item['id'])
    data = item['datos']; data['beam']['spectral_dataset'] = '_tablas'
    tables = source.parent / '_tablas'; tables.mkdir()
    (tables / 'metadata.json').write_text('{}')
    (tables / 'valores.csv').write_text('1,2')
    source.write_text(json.dumps(data))
    case = tmp_path / 'caso'; case.mkdir()
    raw = independent_profile(source, case)
    copied = json.loads(raw)
    target = case / copied['beam']['spectral_dataset']
    assert (target / 'valores.csv').read_text() == '1,2'
    (tables / 'valores.csv').write_text('3,4')
    assert (target / 'valores.csv').read_text() == '1,2'
    assert 'biblioteca/sala.json' in offered_profiles(tmp_path)
    data['beam']['spectral_dataset'] = '../fuera'
    source.write_text(json.dumps(data))
    with pytest.raises(PermissionError):
        independent_profile(source, case)


def test_duplicate_case_keeps_its_spectral_tables(tmp_path):
    case = tmp_path / 'caso'; case.mkdir()
    data = perfiles.read(tmp_path, SOURCE)['datos']
    data['beam']['spectral_dataset'] = 'tablas'
    (case / 'equipo.json').write_text(json.dumps(data))
    tables = case / 'tablas'; tables.mkdir()
    (tables / 'metadata.json').write_text('{}')
    item = perfiles.create(tmp_path, {'desde':'caso/caso/equipo.json', 'nombre':'copia'})
    copy = perfiles.path_for(tmp_path, item['id'])
    metadata = copy.parent / json.loads(copy.read_text(encoding='utf-8'))['beam']['spectral_dataset'] / 'metadata.json'
    (tables / 'metadata.json').unlink()
    assert metadata.read_text() == '{}'
