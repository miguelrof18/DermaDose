from contextlib import closing
import json

from dermadose.app.servicios.resultados import list_results
from dermadose.salida.base_datos import _conectar


def test_months_use_all_filtered_cases(tmp_path):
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
    assert result["meses"] == [("2026-01", 100), ("2026-02", 0), ("2026-03", 1)]
    json.dumps(result, allow_nan=False)


def test_empty_database_and_invalid_dates(tmp_path):
    assert list_results(tmp_path, {})["meses"] == []
    with closing(_conectar(tmp_path / "dermadose.sqlite")) as db, db:
        db.executemany("INSERT INTO casos(caso_id,fecha_procedimiento) VALUES(?,?)", [
            ("a", "20260230"), ("b", "2026-13-01"), ("c", None)])
    assert list_results(tmp_path, {})["meses"] == []
