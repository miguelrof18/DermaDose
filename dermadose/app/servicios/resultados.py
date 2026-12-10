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


@contextmanager
def connection(root):
    db = database_path(root)
    if not db.is_file():
        yield None
        return
    uri = db.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as probe:
        columns = {row[1] for row in probe.execute("PRAGMA table_info(casos)")}
    if not set(COLUMNS).issubset(columns) or "paciente_clave" not in columns:
        with closing(_conectar(db)):
            pass
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.row_factory = sqlite3.Row
        yield con


def filters(query):
    clauses, values = [], []
    for key, op in (("desde", ">="), ("hasta", "<=")):
        if query.get(key):
            day = date.fromisoformat(query[key]).isoformat()
            clauses.append(f"substr(replace(fecha_procedimiento, '-', ''),1,8) {op} ?")
            values.append(day.replace("-", ""))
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
            "auditoria": sorted(name for name in AUDITS if ruta_auditoria(folder, name).is_file()),
            "resumen": {key: summary[key] for key in ("status", "limitation", "warnings", "quantity") if key in summary}}
