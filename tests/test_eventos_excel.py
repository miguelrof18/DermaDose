import zipfile
import xml.etree.ElementTree as ET

from dermadose.salida.xlsx import write_xlsx
from dermadose.salida.reporting import EXCEL_COLUMNS, _date

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _cells(path, sheet=1):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read(f"xl/worksheets/sheet{sheet}.xml"))
    out = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        vals = []
        for c in row.findall("m:c", NS):
            if c.get("t") == "inlineStr":
                vals.append(c.find("m:is/m:t", NS).text)
            else:
                vals.append(float(c.find("m:v", NS).text))
        out.append(vals)
    return out


def test_xlsx_round_trip(tmp_path):
    path = write_xlsx(tmp_path/"t.xlsx", [("eventos", ["a", "b", "c"], [[1, 2.5, "x<y & z"]], None),
                                         ("leyenda", ["columna", "significado"], [["a", "uno"]], [10, 40])])
    with zipfile.ZipFile(path) as z:
        assert {"xl/workbook.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"} <= set(z.namelist())
    rows = _cells(path)
    assert rows[0] == ["a", "b", "c"]
    assert rows[1] == [1.0, 2.5, "x<y & z"]


def test_empty_values_are_blank(tmp_path):
    path = write_xlsx(tmp_path/"t.xlsx", [("eventos", ["a", "b"], [[None, float("nan")]], None)])
    assert _cells(path)[1] == []


def test_columns_and_date():
    assert EXCEL_COLUMNS[:5] == ["evento", "fecha", "tipo", "modo", "protocolo"]
    assert "dosis_max_evento_mgy" in EXCEL_COLUMNS and "T_mesa" in EXCEL_COLUMNS
    assert _date("20180918113133") == "2018-09-18 11:31:33"
    assert _date(None) is None
