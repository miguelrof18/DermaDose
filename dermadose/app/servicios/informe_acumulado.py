"""Vista imprimible de la instantánea del acumulado, sin consultar casos posteriores."""
from datetime import date
from html import escape

STYLE = """
@page {size:A4; margin:16mm}
body {font:10pt/1.45 Arial,sans-serif; color:#192734; margin:0 auto; max-width:180mm; padding:5%; background:white}
header {display:flex;justify-content:space-between;border-bottom:2px solid;padding-bottom:12px;gap:12px}
h1 {text-align:center;text-transform:uppercase;font-size:15pt}
h2 {font-size:11pt;border-bottom:1px solid;padding-bottom:4px;margin-top:24px;break-after:avoid}
section {break-inside:avoid;margin:12px 0;border:1px solid #bdc6cc}
h3 {font-size:10pt;background:#edf2f5;padding:6px;margin:0}
dl {display:grid;grid-template-columns:repeat(4,1fr);margin:0}
div {padding:6px;border-top:1px solid #d5dce0}
dt,small {color:#465865;font-size:8pt}
dd {margin:0;font-weight:bold}
body {overflow-wrap:anywhere}
img {width:100%;max-height:90mm;object-fit:contain}
@media screen and (max-width:560px){dl {grid-template-columns:repeat(2,1fr)}}
@media print {body {padding:0;max-width:none}}
"""


def _value(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:.5g}".replace(".", ",")
    return escape(str(value))


def _block(title, fields):
    cells = "".join(f"<div><dt>{label}</dt><dd>{_value(value)}</dd></div>" for label, value in fields)
    return f"<section><h3>{title}</h3><dl>{cells}</dl></section>"


def render(data, case_id):
    common = data["mapas_sumados_cara_a_cara"]
    summary = [("Procedimientos", data["n_procedimientos"]), ("Desde", data.get("desde")),
               ("Hasta", data.get("hasta"))]
    if common:
        summary.append(("PSD acumulada (Gy)", data["psd_acumulada_gy"]))
    else:
        summary.append(("Suma de PSD · cota superior (Gy)", data["suma_psd_gy"]))
    parts = [f"""<!doctype html><html lang="es"><meta charset="utf-8">
        <title>Informe de dosis acumulada</title><style>{STYLE}</style><body>
        <header><strong>Servicio de Radiofísica Hospitalaria y Protección Radiológica</strong>
        <small>Emisión {date.today():%d/%m/%Y}</small></header>
        <h1>Informe de dosis acumulada en piel</h1>
        <p>Caso de referencia · {_value(case_id)}</p>""",
        _block("Resumen dosimétrico", summary),
        f"<p>PSD = dosis máxima en piel. {_value(data.get('nota'))}</p>",
        "<h2>I. Dosis por superficie compatible</h2>"]
    groups = data["grupos_por_superficie"]
    membership = {}
    for i, group in enumerate(groups, 1):
        ids = group.get("casos", [])
        membership.update(dict.fromkeys(ids, i))
        parts.append(_block(f"Grupo {i} · {_value(group.get('superficie'))} · {len(ids)} procedimientos",
                            [("PSD acumulada (Gy)", group.get("psd_acumulada_gy"))] +
                            [(f"Área ≥ {t} Gy (cm²)", group.get(f"area_{t}gy_cm2")) for t in (2, 3, 5)]))
    if common and data.get("hay_mapa"):
        parts.append('<img src="acumulado.png" alt="Mapa de dosis acumulada">')
    parts.append("<h2>II. Detalle por procedimiento</h2>")
    fields = [("Fecha", "fecha_procedimiento"), ("Hora", "hora_inicio"), ("Sala", "sala"),
              ("Grupo de superficie", None), ("PSD (Gy)", "psd_gy"), ("PSD en 1 cm² (Gy)", "psd_1cm2_gy"),
              ("Área ≥ 3 Gy (cm²)", "area_3gy_cm2"), ("Eventos", "n_eventos"),
              ("Ka,r (Gy)", "ka_r_gy"), ("PKA (Gy·cm²)", "pka_gy_cm2"), ("Escopia (min)", "escopia_min"),
              ("Superficie", "superficie")]
    for i, row in enumerate(data["procedimientos"], 1):
        title = f"{i}. {_value(row.get('procedimiento'))} · Caso {_value(row['caso_id'])}"
        parts.append(_block(title, [(label, row.get(key) if key else membership.get(row["caso_id"]))
                                    for label, key in fields]))
    parts.append("<small>— Dato no disponible en el cálculo guardado. DermaDose · Uso en investigación.</small></body></html>")
    return "".join(parts).encode("utf-8")
