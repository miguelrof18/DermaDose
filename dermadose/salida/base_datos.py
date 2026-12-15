"""Base SQLite común a todos los casos (``dermadose.sqlite``).

Cada caso calculado se añade (o se sustituye, si ya estaba) al terminar. La base vive por
defecto en la carpeta que contiene las carpetas de los casos y la identidad del caso es el
nombre de su carpeta: no guarda nombres, NHC ni otros datos personales.

Tablas:
    casos   una fila por caso: paciente (sexo, edad, peso, talla), procedimiento, equipo,
            indicadores del RDSR, PSD y su localización, métricas de superficie, modelo usado
            y huellas de las entradas.
    eventos una fila por evento de irradiación: tipo, hora, kV, Cu, ángulos, campo, Ka,r,
            PKA, dosis máxima y dosis en el punto de la PSD.
    hda     histograma dosis-área acumulado de cada caso (umbral, área).
Vista:
    v_seguimiento   casos que superan algún nivel de seguimiento (SERAM-SEPR 2012).

Uso:
    python -m dermadose.base CARPETA_DE_CASOS [--base RUTA] [--csv] [--compactar]
reconstruye la base con todos los casos de la carpeta (también los calculados con la
organización anterior de resultados) y, con --csv, exporta cada tabla a CSV.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

NOMBRE_BASE = "dermadose.sqlite"
ESQUEMA = """
CREATE TABLE IF NOT EXISTS casos (
    caso_id TEXT PRIMARY KEY, carpeta TEXT, calculado TEXT, version TEXT, estado TEXT, magnitud TEXT,
    fecha_procedimiento TEXT, hora_inicio TEXT,
    sexo TEXT, edad_anios REAL, peso_kg REAL, talla_cm REAL,
    procedimiento TEXT, region TEXT,
    fabricante TEXT, modelo TEXT, sala TEXT,
    superficie TEXT, modelo_mesa TEXT, t0_mesa REAL, nucleo_retrodispersion INTEGER,
    psd_gy REAL, psd_1cm2_gy REAL, psd_x_mm REAL, psd_y_mm REAL, psd_z_mm REAL, psd_localizacion TEXT,
    ka_r_gy REAL, pka_gy_cm2 REAL, escopia_min REAL, n_eventos INTEGER, n_series INTEGER, n_imagenes INTEGER,
    area_irradiada_cm2 REAL, area_1gy_cm2 REAL, area_2gy_cm2 REAL, area_3gy_cm2 REAL, area_5gy_cm2 REAL,
    dosis_media_gy REAL, d2_gy REAL, d5_gy REAL, d10_gy REAL, integral_dosis_area_gy_cm2 REAL,
    seguimiento INTEGER,
    rdsr_sha256 TEXT, malla_sha256 TEXT, perfil_sha256 TEXT,
    paciente_clave TEXT, paciente_nombre_clave TEXT, psd_u_pct REAL, psd_ic95_inf_gy REAL, psd_ic95_sup_gy REAL
);
CREATE TABLE IF NOT EXISTS eventos (
    caso_id TEXT REFERENCES casos(caso_id) ON DELETE CASCADE, n INTEGER, uid TEXT, plano TEXT,
    tipo TEXT, hora TEXT, kvp REAL, cu_mm REAL, angulo_primario REAL, angulo_secundario REAL,
    campo_ancho_mm REAL, campo_alto_mm REAL, ka_r_gy REAL, pka_gy_cm2 REAL,
    dosis_max_gy REAL, dosis_en_psd_gy REAL, caras_irradiadas INTEGER,
    PRIMARY KEY (caso_id, n)
);
CREATE TABLE IF NOT EXISTS hda (
    caso_id TEXT REFERENCES casos(caso_id) ON DELETE CASCADE, umbral_gy REAL, area_cm2 REAL
);
CREATE INDEX IF NOT EXISTS i_hda ON hda(caso_id);
CREATE INDEX IF NOT EXISTS i_casos_fecha ON casos(fecha_procedimiento);
CREATE INDEX IF NOT EXISTS i_casos_paciente ON casos(paciente_clave, fecha_procedimiento);
CREATE INDEX IF NOT EXISTS i_casos_nombre ON casos(paciente_nombre_clave, fecha_procedimiento);
CREATE INDEX IF NOT EXISTS i_casos_proc ON casos(procedimiento);
CREATE VIEW IF NOT EXISTS v_seguimiento AS
    SELECT caso_id, fecha_procedimiento, procedimiento, psd_gy, ka_r_gy, pka_gy_cm2, escopia_min
    FROM casos WHERE seguimiento = 1 ORDER BY psd_gy DESC;
"""
COLUMNAS_CASO = [c.strip().split()[0] for c in ESQUEMA.split("CREATE TABLE IF NOT EXISTS casos (")[1]
                 .split(");")[0].replace("\n", " ").split(",") if c.strip()]


def ruta_base(carpeta_caso: Path) -> Path:
    return Path(carpeta_caso).resolve().parent/NOMBRE_BASE


def _caso_y_resultados(ruta: Path) -> tuple[str, Path, Path]:
    """(caso_id, carpeta del caso, carpeta de resultados) a partir de una de las dos."""
    ruta = Path(ruta).resolve()
    if ruta.name == "resultados" or (ruta/"mapa_dosis.npz").is_file():
        return (ruta.parent.name if ruta.name == "resultados" else ruta.name), ruta.parent, ruta
    return ruta.name, ruta, ruta/"resultados"


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def resumen_caso(ruta: Path) -> tuple[dict, list[dict], list[tuple]]:
    """Fila de ``casos``, filas de ``eventos`` y puntos del HDA de un caso calculado."""
    from dermadose import __version__
    from dermadose.entrada.paciente import datos_paciente, leer_datos_caso
    from dermadose.salida.informe_pdf import NIVELES, cargar_caso
    caso_id, carpeta, resultados = _caso_y_resultados(ruta)
    caso = cargar_caso(resultados)
    res, audit, seleccion = caso["res"], caso["audit"], caso["seleccion"]
    rdsr = (seleccion or {}).get("rdsr")
    datos = leer_datos_caso(carpeta)
    paciente = datos_paciente(rdsr if rdsr and Path(rdsr).is_file() else None, datos)
    r, eq = caso["rdsr"], caso["equipo"] or {}
    perfil = (eq.get("_profile") or {}).get("device") or {}
    tiempos = sorted(e["t"] for e in caso["eventos"] if e["t"])
    metricas = (res.get("surface_metrics") or {}).get("irradiated_surface") or {}
    psd_xyz = res.get("psd_point_patient_mm") or [None, None, None]
    mesa = eq.get("_table_attenuation") or {}
    procedimiento = datos.get("procedimiento") or r.get("estudio")
    escopia = caso["escopia_min"]
    seguimiento = any(v is not None and v >= u for v, u in (
        (caso["psd"], NIVELES["psd_gy"]), (caso["ka_r"], NIVELES["ka_r_gy"]),
        (caso["kap"], NIVELES["kap_gy_cm2"]), (escopia, NIVELES["escopia_min"])))
    fila = {
        "caso_id": caso_id, "carpeta": str(carpeta), "calculado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version": audit.get("software_version", __version__), "estado": res.get("status"), "magnitud": res.get("quantity"),
        "fecha_procedimiento": f"{tiempos[0]:%Y-%m-%d}" if tiempos else None,
        "hora_inicio": f"{tiempos[0]:%H:%M}" if tiempos else None,
        "sexo": paciente.get("sexo"), "edad_anios": paciente.get("edad_anios"), "peso_kg": paciente.get("peso_kg"),
        "talla_cm": paciente.get("talla_cm"), "procedimiento": procedimiento,
        "region": datos.get("region") or ", ".join(r.get("regiones", [])) or None,
        "fabricante": perfil.get("manufacturer") or eq.get("manufacturer") or r.get("fabricante"),
        "modelo": perfil.get("model") or eq.get("model") or r.get("modelo"),
        "sala": datos.get("sala") or r.get("estacion") or perfil.get("name"),
        "superficie": (seleccion or {}).get("phantom") or ("TC del paciente" if (seleccion or {}).get("mesh_choice") == "patient_stl"
                                                         else audit.get("phantom")),
        "modelo_mesa": mesa.get("model"), "t0_mesa": _f(mesa.get("t0_reference")),
        "nucleo_retrodispersion": int(bool(res.get("scatter_kernel"))),
        "psd_gy": caso["psd"], "psd_1cm2_gy": _f(caso["psd_1cm2"]),
        "psd_x_mm": _f(psd_xyz[0]), "psd_y_mm": _f(psd_xyz[1]), "psd_z_mm": _f(psd_xyz[2]),
        "psd_localizacion": (caso["localizacion"] or {}).get("texto"),
        "ka_r_gy": _f(caso["ka_r"]), "pka_gy_cm2": _f(caso["kap"]), "escopia_min": _f(escopia),
        "n_eventos": res.get("event_count"), "n_series": caso["series"], "n_imagenes": caso["imagenes"],
        "area_irradiada_cm2": caso["area_irradiada"], "area_1gy_cm2": caso["areas"][1.0], "area_2gy_cm2": caso["areas"][2.0],
        "area_3gy_cm2": caso["areas"][3.0], "area_5gy_cm2": caso["areas"][5.0],
        "dosis_media_gy": _f(metricas.get("dmean_gy")), "d2_gy": _f(metricas.get("d2_percent_gy")),
        "d5_gy": _f(metricas.get("d5_percent_gy")), "d10_gy": _f(metricas.get("d10_percent_gy")),
        "integral_dosis_area_gy_cm2": _f((res.get("surface_metrics") or {}).get("dose_area_integral_gy_cm2")),
        "seguimiento": int(seguimiento),
        "rdsr_sha256": audit.get("rdsr_sha256"), "malla_sha256": audit.get("mesh_sha256"),
        "perfil_sha256": audit.get("config_sha256"),
        "paciente_clave": clave_paciente(datos.get("paciente") or r.get("paciente")),
        "paciente_nombre_clave": clave_nombre(datos.get("nombre_paciente") or r.get("nombre_paciente")),
        "psd_u_pct": _f((caso.get("incertidumbre") or {}).get("u_pct")),
        "psd_ic95_inf_gy": _f((caso.get("incertidumbre") or {}).get("psd_p2_5_gy")),
        "psd_ic95_sup_gy": _f((caso.get("incertidumbre") or {}).get("psd_p97_5_gy")),
    }
    eventos = _eventos(caso_id, res, rdsr, caso["eventos"])
    hist = (res.get("surface_metrics") or {}).get("cumulative_dose_area_histogram") or {}
    hda = [(caso_id, _f(u), _f(a)) for u, a in zip(hist.get("dose_gy", []), hist.get("area_at_least_cm2", []))]
    return fila, eventos, hda


def _eventos(caso_id, res: dict, rdsr, informe_ev: list) -> list[dict]:
    psd = {c.get("event_uid"): c.get("dose_at_global_psd_point_gy")
           for c in (res.get("global_psd_event_contributions") or []) if isinstance(c, dict)}
    rdsr_ev = {}
    if rdsr and Path(rdsr).is_file():
        try:
            from dermadose.entrada.rdsr import read_rdsr
            rdsr_ev = {e.uid: e for e in read_rdsr(rdsr).events}
        except Exception:  # noqa: BLE001  (la base no depende de poder releer el RDSR)
            rdsr_ev = {}
    filas = []
    for n, rep in enumerate(res.get("events", []), start=1):
        e = rdsr_ev.get(rep["event_uid"])
        # Tipo y hora del mismo lector que el informe (mismo orden que los eventos del RDSR).
        ie = informe_ev[n-1] if len(informe_ev) == len(res.get("events", [])) else {}
        filas.append({
            "caso_id": caso_id, "n": n, "uid": rep["event_uid"], "plano": rep.get("plane"),
            "tipo": None if not ie else ("escopia" if ie.get("escopia") else "adquisicion"),
            "hora": ie["t"].isoformat(timespec="seconds") if ie and ie.get("t") else None,
            "kvp": _f(getattr(e, "kvp", None)), "cu_mm": _f(getattr(e, "filtration_mm_cu", None)),
            "angulo_primario": _f(getattr(e, "primary_deg", None)), "angulo_secundario": _f(getattr(e, "secondary_deg", None)),
            "campo_ancho_mm": _f(getattr(e, "field_width_mm", None)), "campo_alto_mm": _f(getattr(e, "field_height_mm", None)),
            "ka_r_gy": _f(rep.get("ka_r_gy")), "pka_gy_cm2": None if rep.get("kap_gy_m2") is None else _f(rep["kap_gy_m2"])*1e4,
            "dosis_max_gy": _f(rep.get("maximum_gy")), "dosis_en_psd_gy": _f(psd.get(rep["event_uid"])),
            "caras_irradiadas": rep.get("irradiated_cells")})
    return filas


def clave_paciente(identificador) -> str | None:
    """Clave seudónima del paciente (resumen SHA-256 del identificador): agrupa sus procedimientos
    sin guardar el identificador en la base. None si el caso no trae identificador."""
    texto = str(identificador or "").strip()
    if not texto:
        return None
    from hashlib import sha256
    return sha256(("dermadose-paciente:" + texto).encode("utf-8")).hexdigest()[:20]


def clave_nombre(nombre) -> str | None:
    """Clave seudónima del NOMBRE del paciente: agrupa sus procedimientos para la dosis acumulada.

    El nombre se normaliza (DICOM «APELLIDOS^NOMBRE», mayúsculas, sin tildes ni signos, espacios
    simples) para que el mismo paciente coincida aunque el RDSR lo escriba algo distinto. No se guarda
    el nombre, solo su resumen. None si el caso no trae nombre."""
    import unicodedata
    texto = unicodedata.normalize("NFKD", str(nombre or "")).encode("ascii", "ignore").decode()
    texto = " ".join("".join(c if c.isalnum() else " " for c in texto.upper()).split())
    if not texto or texto in {"ANONIMO", "ANONYMOUS", "ANONYMIZED", "ANONIMIZADO", "NONE"}:
        return None
    from hashlib import sha256
    return sha256(("dermadose-nombre:" + texto).encode("utf-8")).hexdigest()[:20]


def _conectar(base: Path) -> sqlite3.Connection:
    con = sqlite3.connect(base)
    con.execute("PRAGMA foreign_keys = ON")
    # Bases de versiones anteriores: se añaden las columnas nuevas antes de crear los índices.
    existentes = {fila[1] for fila in con.execute("PRAGMA table_info(casos)")}
    if existentes:
        tipos = {c.strip().split()[0]: c.strip().split()[1] for c in ESQUEMA.split("CREATE TABLE IF NOT EXISTS casos (")[1]
                 .split(");")[0].replace("\n", " ").split(",") if c.strip()}
        for columna in COLUMNAS_CASO:
            if columna not in existentes:
                con.execute(f"ALTER TABLE casos ADD COLUMN {columna} {tipos[columna]}")
    con.executescript(ESQUEMA)
    return con


def registrar_caso(ruta: Path, base: Path | None = None) -> Path:
    """Añade o sustituye un caso en la base y escribe su ``resumen.json``. Devuelve la ruta de la base."""
    from dermadose.salida.archivos import escribir_json
    caso_id, carpeta, resultados = _caso_y_resultados(ruta)
    base = Path(base) if base else ruta_base(carpeta)
    fila, eventos, hda = resumen_caso(resultados)
    escribir_json(resultados/"resumen.json", fila)
    with closing(_conectar(base)) as con, con:
        con.execute("DELETE FROM casos WHERE caso_id = ?", (caso_id,))
        con.execute(f"INSERT INTO casos ({', '.join(fila)}) VALUES ({', '.join('?'*len(fila))})", list(fila.values()))
        if eventos:
            cols = list(eventos[0])
            con.executemany(f"INSERT INTO eventos ({', '.join(cols)}) VALUES ({', '.join('?'*len(cols))})",
                            [list(e.values()) for e in eventos])
        con.executemany("INSERT INTO hda VALUES (?, ?, ?)", hda)
    return base


def compactar_resultados(resultados: Path, *, quitar_visor: bool = True) -> int:
    """Pasa una carpeta de resultados de la organización anterior a la actual. Devuelve los bytes ahorrados.

    Comprime resultados.json en auditoria/, mueve allí los JSON de auditoría y las figuras a figuras/,
    reescribe el mapa en float32 sin los mapas por evento y quita RESUMEN.md, mapa_2d.png y, con
    ``quitar_visor``, el visor HTML (se regenera recalculando con --visor).
    """
    from dermadose.salida.archivos import AUDITORIA, FIGURAS, escribir_json
    import json as _json
    resultados = Path(resultados)
    antes = sum(f.stat().st_size for f in resultados.rglob("*") if f.is_file())
    (resultados/AUDITORIA).mkdir(exist_ok=True); (resultados/FIGURAS).mkdir(exist_ok=True)
    if (resultados/"resultados.json").is_file():
        escribir_json(resultados/AUDITORIA/"resultados.json.gz",
                      _json.loads((resultados/"resultados.json").read_text(encoding="utf-8")), comprimido=True)
        (resultados/"resultados.json").unlink()
    for n in ("configuracion_efectiva.json", "seleccion_entrada.json", "diagnostico_geometria.json"):
        if (resultados/n).is_file():
            (resultados/n).replace(resultados/AUDITORIA/n)
    for n in ("mapa_3d.png", "histograma_dosis_area.png"):
        if (resultados/n).is_file():
            (resultados/n).replace(resultados/FIGURAS/n)
    for n in ("RESUMEN.md", "mapa_2d.png") + (("mapa_3d_interactivo.html",) if quitar_visor else ()):
        if (resultados/n).is_file():
            (resultados/n).unlink()
    npz = resultados/"mapa_dosis.npz"
    with np.load(npz, allow_pickle=False) as f:
        viejo = {k: f[k] for k in f.files}
    if "event_dose_gy" in viejo or viejo["dose_gy"].dtype != np.float32:
        nuevo = {"dose_gy": viejo["dose_gy"].astype(np.float32), "format": np.asarray("dermadose-map-2")}
        if viejo.get("faces") is not None and viejo["faces"].size:
            nuevo.update(vertices_mm=viejo["vertices_mm"].astype(np.float32), faces=viejo["faces"].astype(np.int32))
        else:
            nuevo.update({k: viejo[k].astype(np.float32) if viejo[k].dtype.kind == "f" else viejo[k]
                          for k in ("patient_points_mm", "normals", "area_mm2", "axis_rows", "axis_columns") if k in viejo})
        if "patient_coordinate_system" in viejo:
            nuevo["patient_coordinate_system"] = viejo["patient_coordinate_system"]
        tmp = resultados/"mapa_dosis.tmp.npz"
        np.savez_compressed(tmp, **nuevo)
        tmp.replace(npz)
    return antes - sum(f.stat().st_size for f in resultados.rglob("*") if f.is_file())


def exportar_csv(base: Path, carpeta: Path) -> list[Path]:
    salidas = []
    with sqlite3.connect(base) as con:
        for tabla in ("casos", "eventos", "hda"):
            cur = con.execute(f"SELECT * FROM {tabla}")
            ruta = Path(carpeta)/f"dermadose_{tabla}.csv"
            with ruta.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow([d[0] for d in cur.description])
                w.writerows(cur)
            salidas.append(ruta)
    return salidas


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Reconstruye la base SQLite de DermaDose con todos los casos de una carpeta.")
    p.add_argument("carpeta", type=Path, help="Carpeta que contiene una carpeta por caso")
    p.add_argument("--base", type=Path, help=f"Ruta de la base (por defecto CARPETA/{NOMBRE_BASE})")
    p.add_argument("--csv", action="store_true", help="Exportar también las tablas a CSV en la carpeta")
    p.add_argument("--compactar", action="store_true",
                   help="Pasar antes los resultados antiguos a la organización compacta (borra el visor HTML, "
                        "los mapas por evento, RESUMEN.md y mapa_2d.png)")
    a = p.parse_args(argv)
    carpeta = a.carpeta.resolve()
    base = a.base or carpeta/NOMBRE_BASE
    hechos, errores = 0, []
    for caso in sorted(c for c in carpeta.iterdir() if c.is_dir()):
        res = caso/"resultados"
        if not (res/"mapa_dosis.npz").is_file():
            continue
        try:
            if a.compactar:
                ahorro = compactar_resultados(res)
                if ahorro > 0:
                    print(f"{caso.name}: {ahorro/2**20:.1f} MB menos")
            registrar_caso(caso, base)
            hechos += 1
        except Exception as exc:  # noqa: BLE001
            errores.append(f"{caso.name}: {exc}")
    print(f"Base: {base} · {hechos} casos registrados.")
    for e in errores:
        print("AVISO: " + e, file=sys.stderr)
    if a.csv:
        for r in exportar_csv(base, carpeta):
            print("CSV: " + str(r))
    return 0 if not errores else 1


if __name__ == "__main__":
    raise SystemExit(main())
