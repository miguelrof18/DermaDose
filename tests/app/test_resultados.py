from contextlib import closing
import json

import pytest

from dermadose.app.servicios.resultados import list_results, procedure_summary
from dermadose.salida.base_datos import _conectar


def test_grouped_doses_use_all_filtered_cases_and_independent_denominators(tmp_path):
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,procedimiento,psd_gy,ka_r_gy,fecha_procedimiento,sala) "
                       "VALUES(?,?,?,?,?,?)", [
            (str(i), "ICP", 1 if i < 100 else None, .65 if i < 100 else 1.95,
             "2026-01-10" if i < 100 else "20260310", "A") for i in range(101)
        ])
        db.execute("INSERT INTO casos(caso_id,procedimiento,psd_gy,ka_r_gy,sala) "
                   "VALUES('outside','ICP',100,100,'B')")
    result = list_results(tmp_path, {"sala": "A"})
    assert len(result["filas"]) == 100
    row, = result["procedimientos"]
    assert row["n"] == 101 and row["n_psd"] == 100 and row["n_ka_r"] == 101
    assert row["psd_media_gy"] == 1
    assert row["ka_r_media_gy"] == pytest.approx((100 * .65 + 1.95) / 101)
    assert row["nrd_ka_r_gy"] == 1.3
    assert row["ka_r_mediana_gy"] == .65
    assert row["mediana_sobre_nrd_pct"] == 50
    assert result["meses"] == [("2026-01", 100), ("2026-02", 0), ("2026-03", 1)]
    json.dumps(result, allow_nan=False)


def test_aliases_missing_values_zero_and_unmatched_procedures():
    rows = procedure_summary([
        {"procedimiento": " CORONARIOGRAFÍA ", "psd_gy": 0, "ka_r_gy": .53},
        {"procedimiento": "Angiografía coronaria", "psd_gy": None, "ka_r_gy": None},
        {"procedimiento": "TAVI", "psd_gy": float("inf"), "ka_r_gy": -1},
        {"procedimiento": "Coronariografía + ICP", "psd_gy": 1, "ka_r_gy": 2},
        {"procedimiento": None, "psd_gy": None, "ka_r_gy": None},
    ])
    groups = {r["procedimiento"]: r for r in rows}
    ca = groups["Coronariografía"]
    assert ca["n"] == 2 and ca["n_psd"] == 1 and ca["psd_media_gy"] == 0
    assert ca["n_ka_r"] == 1 and ca["media_sobre_nrd_pct"] == 100
    assert ca["nrd_ka_r_gy"] == .53
    assert groups["TAVI"]["ka_r_media_gy"] is None
    for label in ("TAVI", "Coronariografía + ICP", "Sin especificar"):
        assert groups[label]["nrd_ka_r_gy"] is None
        assert groups[label]["media_sobre_nrd_pct"] is None
    json.dumps(rows, allow_nan=False)


def test_empty_database_and_invalid_dates(tmp_path):
    assert list_results(tmp_path, {})["procedimientos"] == []
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,fecha_procedimiento) VALUES(?,?)", [
            ("a", "20260230"), ("b", "2026-13-01"), ("c", None)])
    assert list_results(tmp_path, {})["meses"] == []


def test_procedure_names_offered_by_case_form():
    rows = procedure_summary([
        {"procedimiento": "Coronariografía diagnóstica", "psd_gy": 1, "ka_r_gy": .53},
        {"procedimiento": "Intervención coronaria percutánea (ICP)", "psd_gy": 1, "ka_r_gy": 1.3},
    ])
    assert [row["media_sobre_nrd_pct"] for row in rows] == [100, 100]
