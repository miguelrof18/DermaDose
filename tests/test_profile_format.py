import json
from pathlib import Path

import pytest

from skindose_verifier.config import Factor
from skindose_verifier.domain import InputError
from skindose_verifier.profile import GENERIC, is_simple_profile, to_internal

ROOT = Path(__file__).resolve().parents[1]
AZURION = ROOT/"config"/"perfil_azurion_hemodinamica_1.json"


def test_empty_profile_is_the_generic_one():
    internal = to_internal({"extends": "generico"})
    assert internal["geometry"]["source_to_isocenter_mm"] == 750
    assert internal["geometry"]["source_to_irp_mm"] == 600
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert internal["factors"]["cf"]["value"] == 1.0
    assert "calibration.cf" in internal["_profile"]["assumed_fields"]
    assert internal["validation_status"].endswith("partially_assumed")


def test_azurion_profile_matches_internal_profile():
    data = json.loads(AZURION.read_text(encoding="utf8"))
    assert is_simple_profile(data)
    new = to_internal(data, AZURION.parent)
    old = json.loads((ROOT/"config"/"azurion_benmakhlouf_spekpy.json").read_text(encoding="utf8"))
    for key in ("source_to_isocenter_mm", "source_to_irp_mm", "field_reference", "collimation_shape"):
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
    internal = to_internal({"calibration": {"cf": [{"kvp": 70, "cf": 1.02}, {"kvp": 100, "cf": 1.05}]},
                            "geometry": {"source_to_isocenter_mm": {"value": 800, "source": "manual"}}})
    f = Factor.from_dict("cf", internal["factors"]["cf"])
    assert float(f.evaluate(kvp=85.)) == pytest.approx(1.035)
    assert internal["geometry"]["source_to_isocenter_mm"] == 800
    assert "geometry.source_to_isocenter_mm" not in internal["_profile"]["assumed_fields"]


def test_errors_are_explicit():
    with pytest.raises(InputError, match="bloques desconocidos"):
        to_internal({"tube": {}})
    with pytest.raises(InputError, match="campos desconocidos"):
        to_internal({"geometry": {"sod": 750}})
    with pytest.raises(InputError, match="collimation"):
        to_internal({"geometry": {"collimation": "hexagonal"}})
    # Spectral tables that cannot be found or built (no SpekPy here) do not stop the run.
    internal = to_internal({"beam": {"anode_angle_deg": 7, "fixed_filtration_mm_al": 3.3},
                            "dosimetry": {"surface_factors": "spectral"}})
    assert internal["surface_factors"]["provider"] == "benmakhlouf_2011"
    assert any("tablas espectrales" in w for w in internal["_profile"]["warnings"])


def test_mattress_and_generic_file():
    internal = to_internal(json.loads(AZURION.read_text(encoding="utf8")), AZURION.parent)
    readings = internal["geometry"]["table_calibration"]["radimetrics"]["other_readings_mm"]
    assert readings["colchoneta_bajo_carga"] == 39 and readings["anchura_del_colchon"] == 65
    assert is_simple_profile(json.loads(GENERIC.read_text(encoding="utf8")))
