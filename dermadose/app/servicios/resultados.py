"""Consultas y ficheros de los resultados calculados."""

from collections import Counter
from contextlib import closing, contextmanager
import csv
from datetime import date
import io
import math
from pathlib import Path
import re
import sqlite3
from statistics import median, mean
import unicodedata

from dermadose.salida.archivos import AUDITORIA, FIGURAS, leer_resultados, ruta_auditoria
from dermadose.salida.base_datos import COLUMNAS_CASO, NOMBRE_BASE, _conectar
from .casos import resolve_case
from .busqueda import terms

COLUMNS = tuple(key for key in COLUMNAS_CASO if key not in {
    "carpeta", "paciente_clave", "rdsr_sha256", "malla_sha256", "perfil_sha256"
})
PAGE_SIZE = 100
ARTIFACTS = {
    "informe.pdf": ("informe_dosimetrico.pdf", "application/pdf"),
    "visor": ("mapa_3d_interactivo.html", "text/html"),
    "mapa_3d.png": ("mapa_3d.png", "image/png"),
    "histograma_dosis_area.png": ("histograma_dosis_area.png", "image/png"),
    "mapa_2d.png": ("mapa_2d.png", "image/png"),
}
AUDITS = {"configuracion_efectiva.json", "seleccion_entrada.json", "diagnostico_geometria.json", "incertidumbre.json"}

# Propuestas nacionales españolas DOCCACI (Sánchez et al., Physica Medica 70, 2020).
# Ka,r en Gy; no son NRD de PSD ni límites de dosis individuales.
NRD_SOURCE = "https://pubmed.ncbi.nlm.nih.gov/32032801/"
NRD_KAR = {
    "Coronariografía": 0.530,
    "Intervención coronaria percutánea": 1.300,
}
PROCEDURE_ALIASES = {
    "coronariografia": "Coronariografía", "angiografia coronaria": "Coronariografía",
    "coronariografia diagnostica": "Coronariografía",
    "coronary angiography": "Coronariografía", "ca": "Coronariografía", "cag": "Coronariografía",
    "icp": "Intervención coronaria percutánea", "pci": "Intervención coronaria percutánea",
    "ptca": "Intervención coronaria percutánea", "actp": "Intervención coronaria percutánea",
    "angioplastia coronaria": "Intervención coronaria percutánea",
    "intervencion coronaria percutanea": "Intervención coronaria percutánea",
    "intervencion coronaria percutanea (icp)": "Intervención coronaria percutánea",
    "percutaneous coronary intervention": "Intervención coronaria percutánea",
}


def procedure_summary(rows):
    groups = {}
    for row in rows:
        label = " ".join((row["procedimiento"] or "").split()) or "Sin especificar"
        normalized = "".join(c for c in unicodedata.normalize("NFD", label.casefold())
                             if not unicodedata.combining(c))
        # Solo equivalencias explícitas: los procedimientos mixtos/complejos no se infieren.
        label = PROCEDURE_ALIASES.get(normalized, label)
        groups.setdefault(label, []).append(row)
    result = []
    for label, cases in sorted(groups.items()):
        def valid(key):
            return [r[key] for r in cases if r[key] is not None and math.isfinite(r[key]) and r[key] >= 0]
        psd, kar = valid("psd_gy"), valid("ka_r_gy")
        reference = NRD_KAR.get(label)
        average = mean(kar) if kar else None
        typical = median(kar) if kar else None
        result.append({
            "procedimiento": label, "n": len(cases), "n_psd": len(psd), "n_ka_r": len(kar),
            "psd_media_gy": mean(psd) if psd else None, "ka_r_media_gy": average,
            "ka_r_mediana_gy": typical, "nrd_ka_r_gy": reference,
            "media_sobre_nrd_pct": 100 * average / reference if reference and average is not None else None,
            "mediana_sobre_nrd_pct": 100 * typical / reference if reference and typical is not None else None,
        })
    return result


def monthly_counts(counts):
    if not counts:
        return []
    first, last = min(counts), max(counts)
    start = int(first[:4]) * 12 + int(first[5:]) - 1
    stop = int(last[:4]) * 12 + int(last[5:]) - 1
    return [(f"{index // 12:04d}-{index % 12 + 1:02d}",
             counts[f"{index // 12:04d}-{index % 12 + 1:02d}"]) for index in range(start, stop + 1)]


def database_path(root):
    root = Path(root).resolve()
    path = root / NOMBRE_BASE
    if path.resolve() != path or path.is_symlink():
        raise PermissionError("La base SQLite debe pertenecer a la carpeta de casos.")
    return path


def databases(root):
    """Bases que se consultan juntas: la de la carpeta de casos abierta y la de la carpeta fija de salas."""
    from .casos import rooms_root
    found = []
    for db in (database_path(root), rooms_root() / NOMBRE_BASE):
        if db.is_file() and db not in found:
            found.append(db)
    return found


def _migrated(db):
    uri = db.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as probe:
        columns = {row[1] for row in probe.execute("PRAGMA table_info(casos)")}
    if not set(COLUMNS).issubset(columns) or "paciente_clave" not in columns:
        with closing(_conectar(db)):
            pass
    return uri


@contextmanager
def connection(root):
    found = databases(root)
    if not found:
        yield None
        return
    uris = [_migrated(db) for db in found]
    from .casos import rooms_root
    fixed = rooms_root()
    if len(uris) == 1 and found[0].parent != fixed:
        with closing(sqlite3.connect(uris[0], uri=True)) as con:
            con.row_factory = sqlite3.Row
            yield con
        return
    # Varias bases: vistas temporales casos/eventos/hda con la unión de todas (solo lectura). Las vistas
    # temporales tienen prioridad sobre las tablas, así que las consultas no cambian.
    with closing(sqlite3.connect("file::memory:", uri=True)) as con:
        con.row_factory = sqlite3.Row
        for i, uri in enumerate(uris):
            con.execute(f"ATTACH DATABASE ? AS b{i}", (uri,))
        for table in ("casos", "eventos", "hda"):
            columns = None
            for i in range(len(uris)):
                cols = [r[1] for r in con.execute(f"PRAGMA b{i}.table_info({table})")]
                columns = cols if columns is None else [c for c in columns if c in cols]
            listed = ", ".join(columns)
            selects = []
            for i, db in enumerate(found):
                fields = ", ".join("'sala:' || caso_id AS caso_id" if col == "caso_id" and db.parent == fixed else col for col in columns)
                selects.append(f"SELECT {fields} FROM b{i}.{table}")
            union = " UNION ALL ".join(selects)
            con.execute(f"CREATE TEMP VIEW {table} AS {union}")
        yield con


def filters(query):
    clauses, values = [], []
    for key, op in (("desde", ">="), ("hasta", "<=")):
        if query.get(key):
            day = date.fromisoformat(query[key]).isoformat()
            clauses.append(f"substr(replace(fecha_procedimiento, '-', ''),1,8) {op} ?")
            values.append(day.replace("-", ""))
    search = query.get("buscar", "")
    keys = terms(search)
    if keys:
        clauses.append("(paciente_clave IN (?, ?) OR instr(lower(caso_id), lower(?)) > 0 "
                       "OR instr(lower(procedimiento), lower(?)) > 0)")
        values.extend([*keys, search.strip(), search.strip()])
    if query.get("procedimiento"):
        clauses.append("instr(lower(procedimiento), lower(?)) > 0")
        values.append(query["procedimiento"])
    for key in ("sala", "superficie"):
        if query.get(key):
            clauses.append(f"{key} = ?")
            values.append(query[key])
    for key in ("seguimiento", "varios"):
        if query.get(key) not in (None, "", "0", "1"):
            raise ValueError(f"Filtro inválido: {key}.")
    if query.get("seguimiento") == "1":
        clauses.append("seguimiento = 1")
    if query.get("varios") == "1":
        clauses.append("paciente_clave IN (SELECT paciente_clave FROM casos WHERE paciente_clave IS NOT NULL "
                       "AND paciente_clave <> '' GROUP BY paciente_clave HAVING COUNT(*) > 1)")
    if query.get("psd_min"):
        psd = float(query["psd_min"])
        if not math.isfinite(psd) or psd < 0:
            raise ValueError("La PSD mínima debe ser una dosis no negativa.")
        clauses.append("psd_gy >= ?")
        values.append(psd)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), values


def ordering(query):
    column = query.get("orden", "fecha_procedimiento")
    direction = query.get("dir", "desc").lower()
    if column not in COLUMNS or direction not in {"asc", "desc"}:
        raise ValueError("Orden de resultados inválido.")
    if column == "fecha_procedimiento":
        return f"ORDER BY replace({column}, '-', '') {direction}, hora_inicio {direction}, caso_id ASC"
    return f"ORDER BY {column} IS NULL, {column} {direction}, caso_id ASC"


def list_results(root, query):
    where, args = filters(query)
    order = ordering(query)
    page = int(query.get("pagina", 1))
    if not 1 <= page <= 1_000_000:
        raise ValueError("El número de página no es válido.")
    summary = {"n": 0, "seguimiento": 0, "mediana_psd": None, "max_psd": None}
    result = {"total": 0, "filas": [], "resumen": summary, "histograma": [], "meses": [],
              "procedimientos": [], "nrd_fuente": NRD_SOURCE,
              "columnas": COLUMNS, "pagina": page, "por_pagina": PAGE_SIZE,
              "opciones": {"sala": [], "superficie": []}, "hay_base": False}
    with connection(root) as con:
        if con is None:
            return result
        result["hay_base"] = True
        stats = con.execute("SELECT procedimiento, psd_gy, ka_r_gy, seguimiento, fecha_procedimiento FROM casos" + where, args).fetchall()
        psds = [r["psd_gy"] for r in stats if r["psd_gy"] is not None and math.isfinite(r["psd_gy"])]
        summary.update(n=len(stats), seguimiento=sum(r["seguimiento"] == 1 for r in stats),
                       mediana_psd=median(psds) if psds else None, max_psd=max(psds) if psds else None)
        monthly = Counter()
        for row in stats:
            day = (row["fecha_procedimiento"] or "").replace("-", "")
            if re.fullmatch(r"[0-9]{8}", day):
                try:
                    date(int(day[:4]), int(day[4:6]), int(day[6:]))
                except ValueError:
                    continue
                monthly[day[:4] + "-" + day[4:6]] += 1
        histogram = Counter(math.floor(psd * 2) / 2 for psd in psds)
        rows = con.execute(f"SELECT {', '.join(COLUMNS)} FROM casos{where} {order} LIMIT ? OFFSET ?",
                           (*args, PAGE_SIZE, (page - 1) * PAGE_SIZE))
        page_rows = [dict(row) for row in rows]
        for row in page_rows:
            try:
                artifact(root, row["caso_id"], "informe.pdf")
                row["tiene_informe"] = True
            except (OSError, ValueError):
                row["tiene_informe"] = False
        result.update(total=len(stats), filas=page_rows,
                      histograma=sorted(histogram.items()), meses=monthly_counts(monthly),
                      procedimientos=procedure_summary(stats))
        for key in ("sala", "superficie"):
            result["opciones"][key] = [row[0] for row in con.execute(
                f"SELECT DISTINCT {key} FROM casos WHERE {key} IS NOT NULL AND {key} <> '' ORDER BY {key}")]
    return result


def csv_value(value):
    if isinstance(value, float):
        return str(value).replace(".", ",")
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_csv(root, query, table="casos"):
    where, args = filters(query) if table == "casos" else ("", [])
    order = ordering(query) if table == "casos" else "ORDER BY caso_id"
    columns = {"casos": COLUMNS, "eventos": None, "hda": None}
    if table not in columns:
        raise ValueError("Tabla no disponible.")
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    with connection(root) as con:
        if con is None:
            writer.writerow(columns[table] or ("caso_id",))
        else:
            fields = ", ".join(columns[table]) if columns[table] else "*"
            rows = con.execute(f"SELECT {fields} FROM {table}{where} {order}", args)
            writer.writerow([column[0] for column in rows.description])
            writer.writerows(map(csv_value, row) for row in rows)
    return output.getvalue().encode("utf-8-sig")


def results_folder(root, case_id):
    folder = resolve_case(root, case_id) / "resultados"
    if folder.resolve() != folder:
        raise PermissionError("La carpeta de resultados debe pertenecer al caso.")
    if not folder.is_dir():
        raise FileNotFoundError("Este caso aún no tiene resultados.")
    return folder


def contained_file(folder, file):
    if not file.resolve().is_relative_to(folder) or file.is_symlink():
        raise PermissionError("El fichero debe pertenecer al resultado del caso.")
    if not file.is_file():
        raise FileNotFoundError("El fichero solicitado no está disponible.")
    return file


def viewer_page(path, case_id):
    """Visor 3D guardado, con «Descargar informe dosimétrico» apuntando a la aplicación.

    El enlace del archivo apunta a ``informe_dosimetrico.pdf`` junto al visor (o lleva el PDF incrustado),
    que la aplicación no sirve con ese nombre. Si el PDF existe se descarga de su ruta; si no, la posición
    original del modo «Mover paciente» lo genera.
    """
    import re
    from urllib.parse import quote
    case = quote(case_id, safe="")
    target = (f"/caso/{case}/informe.pdf?descargar=1" if (path.parent / "informe_dosimetrico.pdf").is_file()
              else f"/caso/{case}/interactivo/informe/0")
    html = path.read_text(encoding="utf-8")
    html = re.sub(r'(<a id="descargar-informe"[^>]*?href=")[^"]*(")', lambda m: m.group(1) + target + m.group(2),
                  html, count=1)
    return html.encode("utf-8")


def artifact(root, case_id, name):
    if name not in ARTIFACTS:
        raise FileNotFoundError("El fichero solicitado no está disponible.")
    folder = results_folder(root, case_id)
    filename, mime = ARTIFACTS[name]
    path = folder / filename
    if mime == "image/png" and (folder / FIGURAS / filename).is_file():
        path = folder / FIGURAS / filename
    return contained_file(folder, path), mime


def audit(root, case_id, name):
    if name not in AUDITS:
        raise FileNotFoundError("El fichero de auditoría no está disponible.")
    folder = results_folder(root, case_id)
    import json
    return json.loads(contained_file(folder, ruta_auditoria(folder, name)).read_text(encoding="utf-8"))


def result_rows(root, case_id, table):
    resolve_case(root, case_id)
    orders = {"eventos": "n", "hda": "umbral_gy"}
    if table not in orders:
        raise FileNotFoundError("Vista de resultados no disponible.")
    with connection(root) as con:
        if con is None:
            return []
        return [dict(row) for row in con.execute(f"SELECT * FROM {table} WHERE caso_id = ? ORDER BY {orders[table]}",
                                                  (case_id,))]


def detail(root, case_id):
    folder = results_folder(root, case_id)
    with connection(root) as con:
        row = con.execute(f"SELECT {', '.join(COLUMNS)} FROM casos WHERE caso_id = ?", (case_id,)).fetchone() if con else None
    if row is None:
        raise FileNotFoundError("El caso no consta en la base de resultados.")
    for candidate in (folder / AUDITORIA / "resultados.json.gz", folder / "resultados.json.gz", folder / "resultados.json"):
        if candidate.exists() or candidate.is_symlink():
            contained_file(folder, candidate)
    summary = leer_resultados(folder)
    available = []
    for name in ARTIFACTS:
        try:
            artifact(root, case_id, name)
        except (FileNotFoundError, PermissionError):
            continue
        available.append(name)
    return {"caso": dict(row), "ficheros": available,
            "procedimientos_paciente": related_count(root, case_id), "posiciones": positions(root, case_id),
            "auditoria": sorted(name for name in AUDITS if ruta_auditoria(folder, name).is_file()),
            "resumen": {key: summary[key] for key in ("status", "limitation", "warnings", "quantity") if key in summary}}


COMPARISON_FIELDS = ("psd_gy", "psd_1cm2_gy", "ka_r_gy", "pka_gy_cm2", "escopia_min", "area_3gy_cm2")


def compare_cases(root, ids):
    if (not isinstance(ids, list) or not 2 <= len(ids) <= 4 or
            any(not isinstance(case, str) for case in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Seleccione entre dos y cuatro casos distintos.")
    for case in ids:
        resolve_case(root, case)
    with connection(root) as con:
        if con is None:
            raise FileNotFoundError("Todavía no hay resultados calculados.")
        rows = []
        for case in ids:
            row = con.execute(f"SELECT caso_id, procedimiento, fecha_procedimiento, superficie, "
                              f"{', '.join(COMPARISON_FIELDS)} FROM casos WHERE caso_id = ?", (case,)).fetchone()
            if row is None:
                raise FileNotFoundError("Uno de los casos no consta en la base de resultados.")
            rows.append(dict(row))
    for row in rows:
        row["diferencia_pct"] = {key: 100 * (row[key] - rows[0][key]) / rows[0][key]
                                 if isinstance(row[key], (int, float)) and math.isfinite(row[key]) and
                                 isinstance(rows[0][key], (int, float)) and math.isfinite(rows[0][key]) and rows[0][key] != 0
                                 else None for key in COMPARISON_FIELDS}
    return {"referencia": ids[0], "casos": rows}


def related_count(root, case_id):
    with connection(root) as con:
        if con is None:
            return 0
        row = con.execute("SELECT paciente_clave FROM casos WHERE caso_id = ?", (case_id,)).fetchone()
        if row is None or not row[0]:
            return 0
    # Un mismo procedimiento calculado en varias carpetas o salas cuenta una vez.
    from dermadose.acumulado import procedimientos
    return len(procedimientos(databases(root), row[0], preferir=case_id.removeprefix("sala:")))


def accumulation_options(root, case_id, data):
    if not isinstance(data, dict) or set(data) - {"dias"}:
        raise ValueError("Solo se admite el número de días de la ventana.")
    days = data.get("dias")
    if days is not None and (type(days) is not int or not 1 <= days <= 36500):
        raise ValueError("La ventana debe ser un número entero entre 1 y 36.500 días.")
    resolve_case(root, case_id)
    with connection(root) as con:
        if con is None:
            raise FileNotFoundError("No hay una base de resultados.")
        row = con.execute("SELECT paciente_clave FROM casos WHERE caso_id = ?", (case_id,)).fetchone()
        if row is None or not row[0]:
            raise ValueError("El caso no tiene una clave de paciente para agrupar procedimientos.")
        cases = con.execute("SELECT caso_id, carpeta FROM casos WHERE paciente_clave = ?", (row[0],)).fetchall()
    # La orden existente lee las rutas de la base: comprobarlas antes de ejecutarla. Un procedimiento
    # registrado cuya carpeta o resultados ya no existen (borrado, movido) no impide el acumulado:
    # el motor lo omite y el resumen lo nombra.
    available = 0
    for case in cases:
        try:
            folder = resolve_case(root, case["caso_id"])
            result = results_folder(root, case["caso_id"])
            contained_file(result, result / "mapa_dosis.npz")
        except FileNotFoundError:
            continue
        if not case["carpeta"] or Path(case["carpeta"]).resolve() != folder:
            raise PermissionError("Los procedimientos del acumulado deben pertenecer a la carpeta de casos.")
        available += 1
    if available == 0:
        raise FileNotFoundError("Ningún procedimiento de este paciente tiene resultados calculados.")
    # Todas las bases (carpeta de casos y salas): el acumulado junta los procedimientos de ambas.
    extra = [arg for db in databases(root) for arg in ("--base", str(db))]
    return extra + (["--dias", str(days)] if days is not None else [])


def accumulation_file(root, case_id, name):
    if name not in {"acumulado.json", "mapa_acumulado.png"}:
        raise FileNotFoundError("Fichero del acumulado no disponible.")
    folder = results_folder(root, case_id)
    return contained_file(folder, folder / "acumulado" / name)


def accumulation(root, case_id):
    import json
    result = json.loads(accumulation_file(root, case_id, "acumulado.json").read_text(encoding="utf-8"))
    result.pop("paciente_clave", None)
    result.pop("carpeta", None)
    try:
        accumulation_file(root, case_id, "mapa_acumulado.png")
        result["hay_mapa"] = True
    except FileNotFoundError:
        result["hay_mapa"] = False
    return result


def positions(root, case_id):
    import json
    folder = results_folder(root, case_id)
    history = folder / "posiciones" / "historial.json"
    if not history.exists() and not history.is_symlink():
        return []
    rows = json.loads(contained_file(folder, history).read_text(encoding="utf-8"))
    result = []
    for row in rows:
        number = row.get("number")
        if type(number) is not int or number < 0:
            raise ValueError("El historial de posiciones no es válido.")
        directory = Path(row["directory"])
        if (number == 0 and directory != folder or number > 0 and not directory.is_relative_to(folder / "posiciones")
                or directory.resolve() != directory):
            raise PermissionError("El historial contiene una posición ajena al caso.")
        if directory.is_dir():
            result.append({key: row.get(key) for key in ("number", "label", "offset", "psd_mgy", "seconds")})
    original = next((row["psd_mgy"] for row in result if row["number"] == 0), None)
    for row in result:
        row["diferencia_pct"] = (100 * (row["psd_mgy"] - original) / original
                                  if original and row["psd_mgy"] is not None else None)
    return result
