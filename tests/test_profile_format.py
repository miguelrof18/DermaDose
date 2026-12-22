import json
from pathlib import Path

import pytest

from dermadose.entrada.config import Factor
from dermadose.domain import InputError
from dermadose.entrada.profile import GENERIC, is_simple_profile, to_internal

from perfiles_prueba import completo

ROOT = Path(__file__).resolve().parents[1]
AZURION = ROOT/"equipos"/"azurion_hemodinamica_1.json"


def test_empty_profile_is_the_generic_one():
    internal = to_internal(json.loads(GENERIC.read_text(encoding="utf8")))
    assert internal["geometry"]["source_to_isocenter_mm"] is None   # se lee del RDSR
    assert internal["geometry"]["source_to_irp_mm"] is None
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert internal["factors"]["cf"]["value"] == 1.0
    assert "calibration.cf" in internal["_profile"]["assumed_fields"]
    assert internal["validation_status"].endswith("partially_assumed")


def test_azurion_profile_matches_internal_profile():
    data = json.loads(AZURION.read_text(encoding="utf8"))
    assert is_simple_profile(data)
    new = to_internal(data, AZURION.parent)
    old = json.loads((ROOT/"tests"/"data"/"equipos_internos"/"azurion_benmakhlouf_spekpy.json").read_text(encoding="utf8"))
    for key in ("field_reference", "collimation_shape"):
        assert new["geometry"][key] == old["geometry"][key]
    tc = new["geometry"]["table_calibration"]
    old_tc = json.loads((ROOT/"tests"/"data"/"mesa_formato_antiguo.json").read_text(encoding="utf8"))
    assert tc["motion_matrix_i_per_mm"] == old_tc["motion_matrix_i_per_mm"]
    assert tc["reference"]["marker_table_mm"] == old_tc["reference"]["marker_table_mm"]
    assert (tc["positive_primary_detector"], tc["positive_secondary_detector"]) == \
        (old_tc["positive_primary_detector"], old_tc["positive_secondary_detector"])
    assert new["surface_factors"]["inherent_al_mm"] == old["surface_factors"]["inherent_al_mm"]
    assert Path(new["surface_factors"]["dataset_directory"]).name == "derived_azurion_hvl"
    assert new["table_attenuation"]["al_with_cu_mm"] == old["table_attenuation"]["al_with_cu_mm"]
    # all sixteen measured HVL agree with the spectral tables within 5 %
    rows = new["_profile"]["hvl_check"]
    assert len(rows) == 16 and all(abs(r["relative_difference"]) < 0.05 for r in rows)


def test_bare_numbers_values_and_lists():
    internal = to_internal(completo({"calibration": {"cf": [{"kvp": 70, "cf": 1.02}, {"kvp": 100, "cf": 1.05}]},
                                     "geometry": {"source_to_isocenter_mm": {"value": 800, "source": "manual"}}}))
    f = Factor.from_dict("cf", internal["factors"]["cf"])
    assert float(f.evaluate(kvp=85.)) == pytest.approx(1.035)
    assert internal["geometry"]["source_to_isocenter_mm"] == 800
    assert "geometry.source_to_isocenter_mm" not in internal["_profile"]["assumed_fields"]


def test_errors_are_explicit(monkeypatch, tmp_path):
    import sys
    from dermadose.haz import beam_characterization
    monkeypatch.setitem(sys.modules, "spekpy", None)
    monkeypatch.setattr(beam_characterization, "cache_root", lambda: tmp_path)
    with pytest.raises(InputError, match="bloques desconocidos"):
        to_internal({"tube": {}})
    with pytest.raises(InputError, match="campos desconocidos"):
        to_internal({"geometry": {"sod": 750}})
    with pytest.raises(InputError, match="collimation"):
        to_internal(completo({"geometry": {"collimation": "hexagonal"}}))
    # Spectral tables that cannot be found or built (no SpekPy here) do not stop the run.
    internal = to_internal(completo({"beam": {"anode_angle_deg": 7, "fixed_filtration_mm_al": 3.3, "al_with_cu_filter_mm": 0},
                                     "dosimetry": {"surface_factors": "spectral"}}))
    # Sin herencia: un perfil al que le falta un campo necesario se rechaza y dice cuál.
    sin_cf = completo({}); del sin_cf["calibration"]["cf"]
    with pytest.raises(InputError, match="falta el campo calibration.cf"):
        to_internal(sin_cf)
    with pytest.raises(InputError, match="extends"):
        to_internal(completo({"extends": "generico"}))
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert any("tablas espectrales" in w for w in internal["_profile"]["warnings"])


def test_mattress_and_generic_file():
    internal = to_internal(json.loads(AZURION.read_text(encoding="utf8")), AZURION.parent)
    readings = internal["geometry"]["table_calibration"]["radimetrics"]["other_readings_mm"]
    assert readings["anchura_del_colchon"] == 65 and "colchoneta_bajo_carga" not in readings   # bajo carga: lo calcula el programa
    from dermadose.caso import MATTRESS_LOADED_FRACTION
    assert MATTRESS_LOADED_FRACTION*65 == pytest.approx(65)   # colchoneta rígida
    with pytest.raises(InputError, match="formato de mesa antiguo"):
        to_internal(completo({"table": {"mattress_mm": 65}}))
    sin_densidad = completo({}); del sin_densidad["table"]["tabletop"]["density_g_cm3"]
    with pytest.raises(InputError, match="density_g_cm3"):
        to_internal(sin_densidad)
    assert is_simple_profile(json.loads(GENERIC.read_text(encoding="utf8")))


TEMPLATE = ROOT/"equipos"/"plantilla_equipo.json"


def test_template_loads_and_equals_the_generic_profile():
    """La plantilla se rellena: sin el Al fijo (ni CHR) no se puede usar; rellena, coincide con el genérico."""
    data = json.loads(TEMPLATE.read_text(encoding="utf8"))
    with pytest.raises(InputError, match="falta el campo beam.fixed_filtration_mm_al"):
        to_internal(data, TEMPLATE.parent)
    data["device"] = {"name": "Equipo genérico"}
    data["beam"].update(anode_angle_deg=12, fixed_filtration_mm_al=3.1)
    data["dosimetry"]["surface_factors"] = "benmakhlouf_2011"
    template = to_internal(data, TEMPLATE.parent)
    generic = to_internal(json.loads(GENERIC.read_text(encoding="utf8")))
    for block in ("geometry", "factors", "surface_factors", "table_attenuation"):
        assert template.get(block) == generic.get(block), block


def test_template_documents_every_field():
    from dermadose.entrada.profile import BLOCKS, FIELDS
    template = json.loads(TEMPLATE.read_text(encoding="utf8"))
    for block in BLOCKS:
        fields = {key for key in template[block] if not key.startswith("_")}
        assert fields == FIELDS[block], block
        assert set(template[block]["_ayuda"]) == FIELDS[block], block


def test_null_fields_and_notes_inside_blocks_are_ignored():
    with_notes = to_internal(completo({"geometry": {"_ayuda": {"x": "nota"}, "source_to_isocenter_mm": None,
                                                    "collimation": "circular"}}))
    assert with_notes["geometry"]["source_to_isocenter_mm"] is None
    assert with_notes["geometry"]["collimation_shape"] == "circular"
    with pytest.raises(InputError, match="campos desconocidos"):
        to_internal({"geometry": {"collimaton": "circular"}})


def test_assigned_case_profile_matches_the_azurion_profile(tmp_path):
    """Los casos creados con versiones anteriores guardan su perfil en _perfiles_casos: se sigue leyendo."""
    from uuid import uuid4
    from dermadose.app.servicios.casos import assigned_profile, assignment_directory, independent_profile

    folder = tmp_path / "caso"
    folder.mkdir()
    identifier = "distribuido/" + AZURION.name
    directory, revision = assignment_directory(folder), uuid4().hex
    (directory / revision).mkdir(parents=True)
    (directory / revision / AZURION.name).write_bytes(independent_profile(AZURION, directory / revision))
    (directory / "asignacion.json").write_text(json.dumps(
        {"perfil": identifier, "revision": revision, "archivo": AZURION.name}), encoding="utf-8")
    example, selected = assigned_profile(folder)
    assert selected == identifier
    via_example = to_internal(json.loads(example.read_text(encoding="utf8")), example.parent)
    direct = to_internal(json.loads(AZURION.read_text(encoding="utf8")), AZURION.parent)
    assert via_example["geometry"] == direct["geometry"]
    assert via_example["surface_factors"] == direct["surface_factors"]


def test_radimetrics_emulation_profile():
    """Perfil para comparar con Radimetrics: 6 mm de carbono, colchoneta de 65 mm que no atenúa."""
    path = ROOT/"equipos"/"azurion_hemodinamica_1_radimetrics.json"
    internal = to_internal(json.loads(path.read_text(encoding="utf8")), path.parent)
    att = internal["table_attenuation"]
    assert att["thickness_mm"] == 6 and att["density_g_cm3"] == 1.78 and "mattress" not in att
    table = internal["geometry"]["table_calibration"]
    assert "phantom_anchor" not in table
    assert table["thickness_mm"] == 6        # la geometría usa el espesor de la transmisión
    readings = table["radimetrics"]["other_readings_mm"]
    assert readings == {"anchura_del_colchon": 65, "shoulder_to_head": 300}
    assert internal["factors"]["cf"]["value"] == 1.0
    assert internal["geometry"]["source_to_isocenter_mm"] is None   # se lee del RDSR


def test_retired_phantom_anchor_fields_are_ignored():
    """El maniquí se ancla siempre por los hombros: phantom_anchor y head_from_head_edge_mm se aceptan y no se usan."""
    old = to_internal(completo({"patient": {"phantom_anchor": "head", "head_from_head_edge_mm": 30,
                                            "shoulders_from_head_edge_mm": 350}}))
    table = old["geometry"]["table_calibration"]
    assert "phantom_anchor" not in table
    assert table["radimetrics"]["other_readings_mm"]["shoulder_to_head"] == 350
    assert "head_to_edge" not in table["radimetrics"]["other_readings_mm"]


def test_room_profile_lists_every_option_and_keeps_kernel_off():
    """El perfil de la sala escribe todas las opciones; el núcleo, como objeto con enabled false, sigue apagado."""
    from dermadose.haz.scatter_kernel import parse_settings
    data = json.loads(AZURION.read_text(encoding="utf8"))
    assert set(data["table"]["tabletop"]) == {"thickness_mm", "density_g_cm3"}
    assert set(data["table"]["mattress"]) == {"thickness_mm", "density_g_cm3", "material"}
    assert set(data["table"]["transmission"]) == {"model"}
    assert "posture" not in data["patient"]
    assert not {"phantom_anchor", "head_from_head_edge_mm"} & set(data["patient"])
    assert data["patient"]["shoulders_from_head_edge_mm"]["value"] == 300
    assert {"surface_factors", "scatter_kernel"} <= set(data["dosimetry"])
    assert "aluminium_fallback" not in data["dosimetry"]
    internal = to_internal(data, AZURION.parent)
    assert parse_settings(internal) is None
    # Lo que enciende --dispersion-fuera-campo (caso.py): conserva las opciones del perfil.
    on = parse_settings({"scatter_kernel": {**internal["scatter_kernel"], "enabled": True}})
    assert on is not None and on.margin_mm == 100 and on.grid_mm is None
    assert "calibration.cf" in internal["_profile"]["assumed_fields"]   # cf nominal: sigue avisándose



def test_distributed_profiles_are_standalone(tmp_path):
    """Los perfiles distribuidos funcionan al copiarlos fuera de la biblioteca."""
    files = sorted((ROOT/"equipos").glob("azurion*.json"))
    assert {AZURION.name, "azurion_hemodinamica_1_radimetrics.json"} <= {f.name for f in files}
    for f in files:
        data = json.loads(f.read_text(encoding="utf8"))
        assert "extends" not in data and "_instrucciones" not in data, f.name
        copy = tmp_path/f.name
        copy.write_text(f.read_text(encoding="utf8"), encoding="utf8")
        assert to_internal(json.loads(copy.read_text(encoding="utf8")), tmp_path)["validation_status"]
    with pytest.raises(InputError, match="completo e independiente"):
        to_internal({"extends": "no_existe.json"}, tmp_path)


def test_phantom_back_region_excludes_hands_and_buttocks():
    """El apoyo del maniquí es la espalda: ni las manos (brazos colgando) ni los glúteos."""
    import trimesh
    import numpy as np
    from dermadose.caso import _back_region, _in_region
    data = ROOT/"dermadose"/"data"
    meta = json.loads((data/"icrp145_am.json").read_text(encoding="utf8"))
    v = np.asarray(trimesh.load_mesh(str(data/"icrp145_am.stl"), process=False).vertices)
    region = _back_region(v, meta)
    back = v[_in_region(v, region)]
    deepest = back[np.argmax(back[:, 1])]
    assert region["z_min_mm"] < deepest[2] < region["z_max_mm"]
    assert abs(deepest[0] - region["x_mid_mm"]) <= 100
    assert back[:, 1].max() < v[:, 1].max()      # el punto más posterior de toda la malla (una mano) queda fuera


def test_mattress_without_attenuation_keeps_geometry():
    """attenuates = false: la colchoneta coloca al paciente (65 mm) pero no atenúa."""
    data = json.loads((ROOT/"equipos"/"azurion_hemodinamica_1_radimetrics.json").read_text(encoding="utf8"))
    internal = to_internal(data, ROOT/"equipos")
    assert internal["geometry"]["table_calibration"]["radimetrics"]["other_readings_mm"]["anchura_del_colchon"] == 65
    assert "mattress" not in internal["table_attenuation"]
    data["table"]["mattress"]["attenuates"] = {"value": "true", "source": "prueba"}
    assert "mattress" in to_internal(data, ROOT/"equipos")["table_attenuation"]
