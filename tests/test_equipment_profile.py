"""Equipment profile v2: lossless migration, validation, JSON Schema, check report and engine integration."""
import copy
import json
import sys
from pathlib import Path

import pytest

from skindose_verifier import equipment_profile as ep
from skindose_verifier.config import Equipment
from skindose_verifier.domain import InputError
from skindose_verifier.engine import calculate
from skindose_verifier.rdsr import read_rdsr
from skindose_verifier.synthetic import make_synthetic_rdsr

ROOT = Path(__file__).resolve().parents[1]
V1_PROFILES = ["config/azurion_benmakhlouf_spekpy.json", "config/benmakhlouf_tabulado.json", "config/factores_sinteticos.json",
               "examples/ejemplo/equipo_azurion.json", "examples/equipo_benmakhlouf_investigacion.json",
               "skindose_verifier/data/equipo_sintetico.json"]
SCHEMA_FILE = ROOT/"skindose_verifier/data/equipment_profile.schema.json"


def load(name):
    return json.loads((ROOT/name).read_text(encoding="utf-8"))


def without_record(data):
    return {k: v for k, v in data.items() if k != "_characterization"}


@pytest.fixture
def profile():
    return ep.migrate_v1(load("examples/equipo_benmakhlouf_investigacion.json"))


@pytest.mark.parametrize("name", V1_PROFILES)
def test_migration_to_v2_loses_nothing(name):
    v1 = load(name)
    v2 = ep.migrate_v1(v1)
    assert v2["profile_schema"] == ep.PROFILE_SCHEMA
    assert without_record(ep.compile_profile(v2)) == v1


def test_the_shipped_azurion_v2_profile_is_the_v1_profile():
    v2 = load("config/azurion_perfil_v2.json")
    assert without_record(ep.compile_profile(v2)) == load("config/azurion_benmakhlouf_spekpy.json")


def test_the_slab_model_is_recognised_and_regenerated_exactly():
    v2 = ep.migrate_v1(load("config/azurion_benmakhlouf_spekpy.json"))
    assert v2["table"]["transmission"]["angular"]["model"] == "slab"
    assert "grid" not in v2["table"]["transmission"]["angular"]
    assert ep.migrate_v1(load("config/factores_sinteticos.json"))["table"]["transmission"]["angular"]["model"] == "constant"
    t0 = 0.8
    assert ep.slab_grid(t0)[0] == 1. and ep.slab_grid(t0)[80] == ep.slab_grid(t0)[90]


def test_migration_marks_every_datum_as_assumed_until_a_person_reviews_it(profile):
    counts = ep.compile_profile(profile)["_characterization"]["counts"]
    assert counts["assumed"] > 0 and counts["measured"] == counts["manufacturer"] == counts["literature"] == 0


def test_a_factor_that_is_not_scalar_cannot_be_migrated_silently():
    v1 = load("examples/equipo_benmakhlouf_investigacion.json")
    v1["factors"]["cf"] = {"axes": {"kvp": [50., 100.]}, "grid": [1., 1.1], "provenance": "p", "identifier": "CF"}
    with pytest.raises(InputError, match="no es escalar"):
        ep.migrate_v1(v1)


def test_the_committed_schema_is_the_generated_one():
    assert json.loads(SCHEMA_FILE.read_text(encoding="utf-8")) == ep.build_schema()


def test_every_field_has_a_description_and_the_schema_covers_it():
    for field in ep.FIELDS:
        assert field.help, field.path
    text = SCHEMA_FILE.read_text(encoding="utf-8")
    for field in ep.FIELDS:
        assert f'"{field.path.split(".")[-1]}"' in text, field.path


def test_every_field_is_documented():
    doc = (ROOT/"docs/perfil_de_equipo.md").read_text(encoding="utf-8")
    missing = [f.path for f in ep.FIELDS if f"`{f.path}`" not in doc]
    assert not missing, missing


def test_the_json_schema_accepts_profiles_and_rejects_the_usual_mistakes(profile):
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(ep.build_schema())
    assert not list(validator.iter_errors(profile))
    assert not list(validator.iter_errors(load("config/azurion_perfil_v2.json")))
    for mutate in (lambda p: p["table"]["transmission"]["normal"].update(status="medido"),
                   lambda p: p["geometry"].update(source_to_irp_mm=550),
                   lambda p: p.update(geometri={}),
                   lambda p: p["table"]["transmission"]["normal"].pop("source"),
                   lambda p: p["geometry"].update(rotation_order="x")):
        broken = copy.deepcopy(profile)
        mutate(broken)
        assert list(validator.iter_errors(broken))


@pytest.mark.parametrize("mutate, message", [
    (lambda p: p.pop("geometry"), "sección obligatoria 'geometry'"),
    (lambda p: p.update(geometri={}), "Secciones desconocidas"),
    (lambda p: p["geometry"].update(source_to_isocentre_mm=1.), "Campo desconocido: geometry.source_to_isocentre_mm"),
    (lambda p: p["table"]["transmission"]["normal"].update(status="medido"), "status debe ser uno de"),
    (lambda p: p["table"]["transmission"]["normal"].update(source="  "), "source no puede estar vacío"),
    (lambda p: p["table"]["transmission"]["normal"].pop("source"), "falta source"),
    (lambda p: p["table"]["transmission"].update(normal=0.8), "se requiere un objeto"),
    (lambda p: p["table"]["transmission"]["normal"].update(value=1.2), "como máximo 1"),
    (lambda p: p["table"]["transmission"]["normal"].update(value=float("nan")), "número finito"),
    (lambda p: p["table"]["transmission"]["normal"].update(relative_standard_uncertainty=-.1), "no puede ser negativa"),
    (lambda p: p["geometry"].update(rotation_order="x"), "valor admitido"),
    (lambda p: p["geometry"].pop("source_to_irp_mm"), "campo obligatorio geometry.source_to_irp_mm"),
    (lambda p: p["table"]["transmission"].pop("angular"), "table.transmission.angular"),
    (lambda p: p["table"]["transmission"]["angular"].update(model="lamina"), "model debe ser"),
    (lambda p: p["table"]["transmission"]["angular"].update(value=0.9), "claves no admitidas"),
    (lambda p: p["table"].pop("half_width_mm"), "table.half_width_mm"),
    (lambda p: p["dosimetry"]["surface_factors"].update(inherent_al_mm=3.1), "valor, estado y fuente"),
    (lambda p: p.update(profile_schema="dermadose.equipment/3"), "no admitido"),
])
def test_validation_names_the_problem_and_the_field(profile, mutate, message):
    mutate(profile)
    with pytest.raises(InputError, match=message):
        ep.compile_profile(profile)


def test_the_tube_and_the_table_factors_must_agree():
    v2 = load("config/azurion_perfil_v2.json")
    v2["tube"]["fixed_effective_al_mm"]["value"] = 3.0
    with pytest.raises(InputError, match="deben coincidir"):
        ep.compile_profile(v2)
    v2 = load("config/azurion_perfil_v2.json")
    v2["tube"]["anode_angle_deg"]["value"] = 12.
    with pytest.raises(InputError, match="deben coincidir"):
        ep.compile_profile(v2)


def test_comment_keys_are_allowed_and_extra_v1_is_merged(profile):
    profile["_ayuda"] = "texto"
    profile["geometry"]["_nota"] = "otro"
    profile["extra_v1"]["sweep_samples"] = 3
    assert ep.compile_profile(profile)["sweep_samples"] == 3


def test_the_check_report_separates_measured_from_assumed(profile):
    report = ep.check(profile, ROOT/"examples")
    assert report["valid"] and report["counts"]["assumed"] > 0 and report["counts"]["measured"] == 0
    assert all(item["needs_attention"] for item in report["items"])
    profile["table"]["transmission"]["normal"].update(status="measured", source="cámara de ionización, 80 kV, 5 puntos")
    report = ep.check(profile, ROOT/"examples")
    assert report["counts"]["measured"] == 1
    normal = next(i for i in report["items"] if i["path"] == "table.transmission.normal")
    assert normal["status"] == "measured" and not normal["needs_attention"]
    text = ep.format_report(report)
    assert "cómo medirlo" in text and "measured" in text and "No valida el equipo" in text
    declared = {item["path"] for item in report["not_declared"]}
    assert "dosimetry.rdsr_relative_standard_uncertainty" in declared


def test_the_check_report_validates_the_components_of_a_profile_without_a_case():
    report = ep.check(load("config/azurion_perfil_v2.json"), ROOT/"config")
    assert {"factores", "calibración de la mesa", "tablas espectrales"} <= set(report["validated"])
    assert "al calcular un caso" in report["scope"]


def test_check_rejects_a_dataset_that_does_not_exist():
    v2 = load("config/azurion_perfil_v2.json")
    v2["dosimetry"]["surface_factors"]["dataset_directory"] = "no_existe"
    with pytest.raises(Exception):
        ep.check(v2, ROOT/"config")


def test_the_engine_reads_v1_and_v2_equally_and_records_the_characterization(tmp_path):
    v1 = load("examples/equipo_benmakhlouf_investigacion.json")
    v2 = ep.migrate_v1(v1)
    events = read_rdsr(make_synthetic_rdsr(tmp_path/"synthetic.dcm", event_count=3)).events
    plain = calculate(events, Equipment.from_dict(v1, base_directory=ROOT/"examples"), "skin_dose", detailed=False)
    compiled = calculate(events, Equipment.from_dict(v2, base_directory=ROOT/"examples"), "skin_dose", detailed=False)
    assert (plain.total_gy == compiled.total_gy).all()
    assert plain.summary["equipment_characterization"] is None
    record = compiled.summary["equipment_characterization"]
    assert record["profile_schema"] == ep.PROFILE_SCHEMA and record["counts"]["assumed"] > 0


def test_the_launcher_recognises_both_formats():
    assert ep.looks_like_equipment(load("config/azurion_benmakhlouf_spekpy.json"))
    assert ep.looks_like_equipment(load("config/azurion_perfil_v2.json"))
    assert not ep.looks_like_equipment({"version": 1})
    assert not ep.looks_like_equipment([])


def test_command_line(tmp_path, monkeypatch, capsys):
    out = tmp_path/"perfil.json"
    source = ROOT/"config/azurion_benmakhlouf_spekpy.json"
    monkeypatch.setattr(sys, "argv", ["equipment_profile", "migrate", str(source), "--out", str(out)])
    ep.main()
    assert "assumed" in capsys.readouterr().out and out.is_file()
    monkeypatch.setattr(sys, "argv", ["equipment_profile", "migrate", str(source), "--out", str(out)])
    with pytest.raises(SystemExit):
        ep.main()
    schema = tmp_path/"esquema.json"
    monkeypatch.setattr(sys, "argv", ["equipment_profile", "schema", "--out", str(schema)])
    ep.main()
    assert json.loads(schema.read_text(encoding="utf-8")) == ep.build_schema()
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["equipment_profile", "check", str(ROOT/"config/azurion_perfil_v2.json"), "--json"])
    ep.main()
    assert json.loads(capsys.readouterr().out)["valid"] is True
    monkeypatch.setattr(sys, "argv", ["equipment_profile", "check", str(source)])
    with pytest.raises(SystemExit):
        ep.main()


def test_the_launcher_finds_and_compiles_a_v2_profile_in_the_case_folder(tmp_path):
    from skindose_verifier.example_runner import ExampleError, prepare_example
    v2 = load("config/azurion_perfil_v2.json")
    del v2["table"]["calibration"]
    v2["table"].update(half_width_mm=250., half_length_mm=1580.)
    v2["extra_v1"]["azurion_profile"]["reference_table_from_first_event"] = True
    (tmp_path/"perfil_v2.json").write_text(json.dumps(v2), encoding="utf-8")
    (tmp_path/"caso.dcm").write_bytes(b"")
    # The pre-0.7 rule lives in the compiled (internal) profile, so reaching it proves the v2 file was found and compiled.
    with pytest.raises(ExampleError, match="anterior a DermaDose 0.7.0"):
        prepare_example(tmp_path, mesh="xcat")
