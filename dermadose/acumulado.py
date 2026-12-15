"""Dosis en piel acumulada de un paciente en varios procedimientos.

Las lesiones cutáneas aparecen sobre todo cuando un paciente repite procedimientos en pocas semanas.
Este módulo reúne, con la base SQLite de DermaDose, los procedimientos del mismo paciente dentro de
una ventana (60 días por defecto, hasta el procedimiento más reciente o una fecha dada) y suma sus
mapas de dosis:

* Si todos los procedimientos están calculados sobre la misma superficie (misma malla: el mismo
  maniquí ICRP o la misma TC del paciente), los mapas se suman cara a cara y se obtiene la PSD
  acumulada, su localización y las áreas por encima de 2, 3 y 5 Gy.
* Si las superficies difieren (TC distintas, o TC y maniquí), los mapas no se pueden sumar punto a
  punto: se suman por grupos de superficie y se da la suma de las PSD como cota superior conservadora.

Los procedimientos de un mismo paciente se reconocen por su clave seudónima (``paciente_clave``),
un resumen del identificador del RDSR (PatientID) o de ``paciente`` en ``datos_informe.json``.

Uso::

    python -m dermadose.acumulado --base C:\\casos\\dermadose.sqlite --caso paciente01 [--hasta 2026-12-09]
    python -m dermadose.acumulado --base C:\\casos\\dermadose.sqlite --paciente-id 12345678

Escribe ``acumulados/<clave>_<fecha>/`` junto a la base: ``acumulado.json``, ``mapa_dosis_acumulada.npz``.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

UMBRALES_GY = (2.0, 3.0, 5.0)


def _resultados(carpeta: str) -> Path:
    ruta = Path(carpeta)
    return ruta/"resultados" if (ruta/"resultados"/"mapa_dosis.npz").is_file() else ruta


def _huellas(fila: dict) -> set:
    """Lo que identifica un procedimiento aunque se haya importado en otra carpeta o sala: el mismo RDSR
    (huella SHA-256) o la misma fecha, hora de inicio, número de eventos, Ka,r y PKA del RDSR."""
    huellas = set()
    if fila.get("rdsr_sha256"):
        huellas.add(("rdsr", fila["rdsr_sha256"]))
    if not huellas and fila.get("fecha_procedimiento") and fila.get("hora_inicio") and fila.get("ka_r_gy") is not None:
        huellas.add(("datos", fila["fecha_procedimiento"], str(fila["hora_inicio"])[:8], fila.get("n_eventos"),
                     round(float(fila["ka_r_gy"]), 5), None if fila.get("pka_gy_cm2") is None
                     else round(float(fila["pka_gy_cm2"]), 4)))
    return huellas


def _sin_repetidos(filas: list[dict], preferir: str | None = None) -> list[dict]:
    """Un procedimiento calculado varias veces (en el ejemplo y en una sala, por ejemplo) cuenta una vez.
    Se conserva el caso pedido, si está; si no, uno con resultados y, entre ellos, el último calculado.
    Los demás quedan en ``duplicados`` de la fila conservada."""
    def orden(f):
        con_mapa = bool(f.get("carpeta")) and (_resultados(f["carpeta"])/"mapa_dosis.npz").is_file()
        return (f["caso_id"] != preferir, not con_mapa, "" if not f.get("calculado") else
                "".join(chr(0x10FFFF - ord(c)) for c in f["calculado"]))
    grupos: list[tuple[set, list]] = []
    for fila in filas:
        huellas = _huellas(fila)
        unidos = [g for g in grupos if huellas & g[0]]
        nuevo = (set(huellas), [fila])
        for g in unidos:
            nuevo[0].update(g[0]); nuevo[1].extend(g[1]); grupos.remove(g)
        grupos.append(nuevo)
    salida = []
    for _, miembros in grupos:
        miembros.sort(key=orden)
        elegido = dict(miembros[0])
        elegido["duplicados"] = [m["caso_id"] for m in miembros[1:]]
        salida.append(elegido)
    salida.sort(key=lambda f: (f.get("fecha_procedimiento") or "", f.get("hora_inicio") or ""))
    return salida


def _bases(base) -> list[Path]:
    """Una base o varias (la de la carpeta de casos y la de las salas): se consultan juntas."""
    vistas, salida = set(), []
    for b in (base if isinstance(base, (list, tuple)) else [base]):
        if b and Path(b).is_file() and Path(b).resolve() not in vistas:
            vistas.add(Path(b).resolve()); salida.append(Path(b))
    return salida


def _consulta(base, sql: str, args: tuple) -> list[dict]:
    filas = []
    for b in _bases(base):
        con = sqlite3.connect(b)
        con.row_factory = sqlite3.Row
        try:
            filas += [dict(f) for f in con.execute(sql, args)]
        finally:
            con.close()
    return filas


def procedimientos(base, clave: str, dias: int | None = None, hasta: str | None = None,
                   preferir: str | None = None) -> list[dict]:
    """Procedimientos del paciente hasta ``hasta`` (todo su histórico; con ``dias``, solo esa ventana), por fecha,
    cada uno una sola vez aunque esté calculado en varias carpetas o salas."""
    filas = _consulta(base,
        "SELECT caso_id, carpeta, fecha_procedimiento, hora_inicio, procedimiento, psd_gy, malla_sha256, superficie, "
        "sala, ka_r_gy, pka_gy_cm2, escopia_min, n_eventos, psd_1cm2_gy, area_3gy_cm2, "
        "region, fabricante, modelo, n_series, n_imagenes, psd_localizacion, area_irradiada_cm2, "
        "area_2gy_cm2, area_5gy_cm2, dosis_media_gy, psd_ic95_inf_gy, psd_ic95_sup_gy, rdsr_sha256, calculado "
        "FROM casos WHERE paciente_clave = ? "
        "ORDER BY fecha_procedimiento, hora_inicio", (clave,))
    # Mantener las dos versiones identificables dentro del acumulado.
    seen = set()
    for f in filas:
        if f["caso_id"] in seen:
            f["caso_id"] = "otra:" + f["caso_id"]
        seen.add(f["caso_id"])
    if hasta and preferir:
        hora = next((f["hora_inicio"] for f in filas if f["caso_id"] == preferir), None)
        if hora:
            filas = [f for f in filas if f["fecha_procedimiento"] != hasta or (f["hora_inicio"] or "") <= hora]
    filas = _sin_repetidos(filas, preferir)
    if dias is None and hasta is None:
        return filas
    filas = [f for f in filas if f["fecha_procedimiento"]]
    if not filas:
        return []
    fin = date.fromisoformat(hasta) if hasta else max(date.fromisoformat(f["fecha_procedimiento"]) for f in filas)
    inicio = fin - timedelta(days=dias-1) if dias else date.min
    return [f for f in filas if inicio <= date.fromisoformat(f["fecha_procedimiento"]) <= fin]


def acumular(base, clave: str, dias: int | None = None, hasta: str | None = None, salida: Path | None = None,
             *, generar_figura: bool = False, preferir: str | None = None) -> dict:
    """Suma los mapas de los procedimientos del paciente en la ventana y escribe el resultado."""
    from dermadose.salida.archivos import cargar_mapa
    casos = procedimientos(base, clave, dias, hasta, preferir)
    if not casos:
        raise ValueError("No hay procedimientos de ese paciente en la base dentro de la ventana.")
    # Procedimientos registrados cuyos resultados ya no están (carpeta borrada o movida): se omiten y se nombran.
    omitidos = [c for c in casos if not c["carpeta"] or not (_resultados(c["carpeta"])/"mapa_dosis.npz").is_file()]
    casos = [c for c in casos if c not in omitidos]
    if not casos:
        raise ValueError("Ningún procedimiento de ese paciente tiene su mapa de dosis disponible.")
    grupos: dict[str, dict] = {}
    for caso in casos:
        mapa = cargar_mapa(_resultados(caso["carpeta"]))
        dosis = np.asarray(mapa["dose_gy"], dtype=float).ravel()
        clave_malla = caso["malla_sha256"] or f"sin-malla-{caso['caso_id']}"
        grupo = grupos.get(clave_malla)
        if grupo is not None and (grupo["dosis"].shape != dosis.shape or
                any(not np.array_equal(grupo["mapa"][k], mapa[k]) for k in ("faces","vertices_mm","patient_points_mm"))):
            clave_malla = f"{clave_malla}-{caso['caso_id']}"
            grupo = None
        if grupo is None:
            grupo = grupos[clave_malla] = {"casos": [], "dosis": np.zeros_like(dosis), "mapa": mapa,
                                           "superficie": caso["superficie"]}
        grupo["dosis"] += dosis
        grupo["casos"].append(caso["caso_id"])
        caso["psd_gy"] = float(caso["psd_gy"]) if caso["psd_gy"] is not None else float(dosis.max())
    por_id = {c["caso_id"]: c for c in casos}
    resumen_grupos = []
    for clave_malla, grupo in grupos.items():
        dosis, mapa = grupo["dosis"], grupo["mapa"]
        area_cm2 = np.asarray(mapa["area_mm2"], dtype=float).ravel()/100.
        indice = int(np.argmax(dosis))
        # Recuperar solo el vector de dosis, sin conservar todas las mallas en memoria.
        for identificador in grupo["casos"]:
            caso = por_id[identificador]
            if len(grupo["casos"]) == 1:
                aporte = dosis[indice]
            else:
                with np.load(_resultados(caso["carpeta"])/"mapa_dosis.npz", allow_pickle=False) as archivo:
                    aporte = archivo["dose_gy"].ravel()[indice]
            caso["aporte_maximo_gy"] = float(aporte)
        area = float(area_cm2[dosis > 0].sum())
        resumen_grupos.append({
            "area_irradiada_cm2": area,
            "dosis_media_gy": float(np.dot(dosis, area_cm2)/area) if area else None,
            "superficie": grupo["superficie"], "malla_sha256": clave_malla, "casos": grupo["casos"],
            "psd_acumulada_gy": float(dosis[indice]),
            "psd_punto_mm": np.round(np.asarray(mapa["patient_points_mm"])[indice], 1).tolist(),
            **{f"area_{u:g}gy_cm2": round(float(area_cm2[dosis >= u].sum()), 1) for u in UMBRALES_GY}})
    sumable = len(grupos) == 1
    principal = max(resumen_grupos, key=lambda g: g["psd_acumulada_gy"])
    resultado = {
        "paciente_clave": clave, "ventana_dias": dias, "desde": next((c["fecha_procedimiento"] for c in casos if c["fecha_procedimiento"]), None),
        "hasta": casos[-1]["fecha_procedimiento"] if not hasta else hasta, "n_procedimientos": len(casos),
        "procedimientos": [{k: c[k] for k in ("caso_id", "fecha_procedimiento", "hora_inicio", "procedimiento",
                                              "superficie", "psd_gy", "sala", "ka_r_gy", "pka_gy_cm2",
                                              "escopia_min", "n_eventos", "psd_1cm2_gy", "area_3gy_cm2",
                                              "region", "fabricante", "modelo", "n_series", "n_imagenes",
                                              "psd_localizacion", "area_irradiada_cm2", "area_2gy_cm2",
                                              "area_5gy_cm2", "dosis_media_gy", "psd_ic95_inf_gy",
                                              "psd_ic95_sup_gy", "aporte_maximo_gy")} for c in casos],
        "mapas_sumados_cara_a_cara": sumable,
        "psd_acumulada_gy": principal["psd_acumulada_gy"] if sumable else None,
        "suma_psd_gy": float(sum(c["psd_gy"] for c in casos)),
        "grupos_por_superficie": resumen_grupos,
        "nota": ("Mapas sumados cara a cara sobre la misma superficie." if sumable else
                 "Los procedimientos usan superficies distintas: los mapas solo se suman dentro de cada superficie. "
                 "La suma de las PSD es una cota superior conservadora de la PSD acumulada."),
        "omitidos": [{"caso_id": c["caso_id"], "fecha_procedimiento": c["fecha_procedimiento"]} for c in omitidos],
        "duplicados": {c["caso_id"]: c["duplicados"] for c in casos if c.get("duplicados")},
    }
    repetidos = [d for c in casos for d in c.get("duplicados", [])]
    if repetidos:
        resultado["nota"] += (" Se cuentan una sola vez los procedimientos calculados en varias carpetas o salas "
                              "(mismo RDSR); no se suman de nuevo: " + ", ".join(repetidos) + ".")
    if omitidos:
        resultado["nota"] += (" No se incluyen " + ", ".join(c["caso_id"] for c in omitidos) +
                              ": están registrados en la base pero sus resultados ya no están en su carpeta.")
    salida = Path(salida) if salida else _bases(base)[0].resolve().parent/"acumulados"/f"{clave}_{resultado['hasta']}"
    salida.mkdir(parents=True, exist_ok=True)
    (salida/"acumulado.json").write_text(json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    grupo = grupos[principal["malla_sha256"]]
    datos = {"dose_gy": grupo["dosis"].astype(np.float32), "format": np.asarray("dermadose-map-2")}
    for k in ("vertices_mm", "faces", "normals"):
        if k in grupo["mapa"]:
            datos[k] = grupo["mapa"][k]
    np.savez_compressed(salida/"mapa_dosis_acumulada.npz", **datos)
    (salida/"mapa_acumulado.png").unlink(missing_ok=True)
    if sumable and np.size(datos.get("faces", [])) and "normals" in datos and generar_figura:
        try:
            _figura(salida/"mapa_acumulado.png", grupo, resultado)
        except (ImportError, ValueError, RuntimeError, OSError) as exc:
            (salida/"mapa_acumulado.png").unlink(missing_ok=True)
            print(f"No se pudo representar el mapa acumulado: {exc}", file=sys.stderr)
    resultado["carpeta"] = str(salida)
    return resultado


def _figura(ruta: Path, grupo: dict, resultado: dict) -> None:
    from matplotlib.colors import LinearSegmentedColormap
    from dermadose.salida.surface_views import save_surface_views
    mapa = grupo["mapa"]
    if mapa.get("faces") is None or not np.size(mapa["faces"]):
        return
    paleta = LinearSegmentedColormap.from_list("dermadose", [(0, "#2ca25f"), (.33, "#ffe34d"), (.67, "#fb8c00"), (1, "#d7191c")])
    titulo = (f"Dosis en piel acumulada · {resultado['n_procedimientos']} procedimientos "
              f"({resultado['desde']} a {resultado['hasta']})")
    save_surface_views(ruta, np.asarray(mapa["vertices_mm"], dtype=float), np.asarray(mapa["faces"]), grupo["dosis"],
                       np.asarray(mapa["normals"]), ct_lps=True, palette=paleta, title=titulo)


def clave_de_caso(base, caso_id: str) -> str:
    filas = _consulta(base, "SELECT paciente_clave FROM casos WHERE caso_id = ?", (caso_id,))
    fila = (filas[0]["paciente_clave"],) if filas else None
    if not fila:
        raise ValueError(f"El caso {caso_id} no está en la base.")
    if not fila[0]:
        raise ValueError(f"El caso {caso_id} no tiene identificador del paciente (PatientID del RDSR o «paciente» en "
                         "datos_informe.json): no se puede agrupar con otros procedimientos.")
    return fila[0]


def resumen_para_caso(base, caso_id: str, dias: int | None = None) -> dict | None:
    """Acumulado de todo el histórico del paciente hasta este caso, si tiene procedimientos previos; si no, None."""
    try:
        clave = clave_de_caso(base, caso_id)
    except ValueError:
        return None
    filas = _consulta(base, "SELECT fecha_procedimiento FROM casos WHERE caso_id = ?", (caso_id,))
    fecha = filas[0]["fecha_procedimiento"] if filas else None
    if not fecha or len(procedimientos(base, clave, dias, fecha, caso_id)) < 2:
        return None
    resultado = acumular(base, clave, dias, fecha, preferir=caso_id)
    resultado["caso_actual"] = caso_id
    return resultado


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dosis en piel acumulada de un paciente en varios procedimientos.")
    parser.add_argument("--base", type=Path, required=True, action="append",
                        help="Base SQLite de DermaDose (dermadose.sqlite); se puede repetir para juntar varias")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--caso", help="Identificador de un caso del paciente (nombre de su carpeta)")
    grupo.add_argument("--paciente-id", help="Identificador del paciente (PatientID del RDSR o «paciente» de datos_informe.json)")
    grupo.add_argument("--clave", help="Clave seudónima del paciente (columna paciente_clave)")
    parser.add_argument("--dias", type=int, help="Solo los últimos N días (por defecto, todo el histórico)")
    parser.add_argument("--hasta", help="Último día de la ventana, AAAA-MM-DD (por defecto, el último procedimiento)")
    parser.add_argument("--salida", type=Path, help="Carpeta de salida")
    args = parser.parse_args(argv)
    try:
        from dermadose.salida.base_datos import clave_paciente
        clave = args.clave or (clave_paciente(args.paciente_id) if args.paciente_id else clave_de_caso(args.base, args.caso))
        r = acumular(args.base, clave, args.dias, args.hasta, args.salida, generar_figura=True,
                     preferir=getattr(args, "caso", None))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"ERROR CONTROLADO: {exc}", file=sys.stderr)
        return 2
    print(f"{r['n_procedimientos']} procedimientos del {r['desde']} al {r['hasta']}" + (f" (ventana de {r['ventana_dias']} días)." if r['ventana_dias'] else " (todo el histórico)."))
    for p in r["procedimientos"]:
        print(f"  {p['fecha_procedimiento']} {p['hora_inicio'] or ''}  {p['caso_id']}: PSD {p['psd_gy']:.2f} Gy")
    if r["mapas_sumados_cara_a_cara"]:
        print(f"PSD acumulada: {r['psd_acumulada_gy']:.2f} Gy (mapas sumados cara a cara).")
    else:
        print(f"Superficies distintas: suma de las PSD {r['suma_psd_gy']:.2f} Gy (cota superior).")
    print("Resultados en " + r["carpeta"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
