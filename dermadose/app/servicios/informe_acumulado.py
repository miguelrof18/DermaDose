"""Informe imprimible de la instantánea del acumulado, sin consultar casos posteriores."""
from datetime import date
from html import escape
from math import isfinite

STYLE = """
@page {
  size: A4; margin: 15mm 15mm 17mm;
  @bottom-left { content: "DermaDose    /    Dosis acumulada en piel    /    Investigación"; font: 8pt Arial; color: #536879 }
  @bottom-right { content: counter(page) "   /   " counter(pages); font: 8pt Arial; color: #536879 }
}
* {box-sizing:border-box}
html {background:#e8eef2; color:#17324b; font:10pt/1.4 Arial,sans-serif;
      font-variant-numeric:tabular-nums; overflow-wrap:anywhere}
body {margin:18px auto; max-width:210mm; background:white; padding:14mm 15mm;
      box-shadow:0 4px 24px #1233}
header,footer,.row,.case {display:flex; align-items:center; justify-content:space-between; gap:12px}
header {padding-bottom:12px; border-bottom:2px solid #163b53}
.brand {font-size:16pt; font-weight:700; letter-spacing:-.7px}
.brand span,.number,.dose {color:#006e70}
.service {font-size:8pt; max-width:65%; text-align:right}
h1 {font-size:22pt; line-height:1.15; letter-spacing:-.7px; margin:22px 0 6px}
small,.meta,footer,figcaption {font-size:8.5pt; color:#496173}
.hero {margin:18px 0 10px; padding:16px; border-left:4px solid #057e7c;
       background:#ecf6f5; display:grid; grid-template-columns:1.5fr 1fr 1fr; align-items:center}
.hero div+div {border-left:1px solid #afcdcf; text-align:center}
.hero b {display:block; font-size:17pt}
.hero .dose {font-size:26pt; line-height:1.2; letter-spacing:-.7px}
.dose em {font:normal 13pt Arial}
.bound {background:#fcf4e4; border-color:#996116}
.bound .dose {color:#83520f}
p {margin:6px 0; font-size:9pt}
h2 {margin:22px 0 9px; font-size:13pt; letter-spacing:-.2px; break-after:avoid}
.number {font-size:9pt; margin-right:10px; letter-spacing:1px}
table {border-collapse:collapse; width:100%; table-layout:fixed; font-size:9pt}
th,td {padding:8px 5px; text-align:right; border-bottom:1px solid #d5e0e5}
th {background:#eef3f6; font-size:8pt; color:#334e61}
th:first-child,td:first-child {text-align:left; width:27%}
tr,article,figure,.hero,footer {break-inside:avoid}
article {border-top:1px solid #b9cbd4; padding:10px 0}
.case strong {font-size:11pt}
.case .dose {text-align:right; white-space:nowrap; font-size:12pt}
.case small {display:block}
.index {color:#477183; font-size:9pt; margin-right:7px}
.track {background:#e3edef; height:5px; margin:8px 0}
.track i {display:block; border-top:5px solid #127f82}
dl {display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:6px; margin:8px 0 0}
dt {color:#496173; font-size:8pt}
dd {margin:0; font-weight:600}
figure {margin:15px 0}
img {width:100%;max-height:90mm;object-fit:contain}
footer {border-top:1px solid #91aab8; padding-top:10px; margin-top:18px}
@media screen and (max-width:780px) {
  body {margin:0; padding:4vw}
  dl {grid-template-columns:repeat(3,minmax(0,1fr))}
  .hero {padding:12px 8px}
  .hero .dose {font-size:20pt}
}
@media screen and (max-width:540px) {
  h1 {font-size:18pt}
  .hero {grid-template-columns:1fr 1fr; gap:10px}
  .hero div:first-child {grid-column:1/-1; text-align:center}
  .hero div:nth-child(2) {border:0}
  dl {grid-template-columns:repeat(2,minmax(0,1fr))}
  th,td {font-size:7.5pt;padding:6px 2px}
  .case {flex-wrap:wrap}
  .meta {align-items:start;flex-wrap:wrap;gap:3px}
}
@media print {
  html,body {background:white; margin:0; padding:0; max-width:none; box-shadow:none}
  * {print-color-adjust:exact; -webkit-print-color-adjust:exact}
  article {padding:8px 0}
  footer {margin-top:10px}
  thead {display:table-header-group}
  h2+p {break-after:avoid}
}
"""


def _value(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:.5g}".replace(".", ",") if isfinite(value) else "—"
    return escape(str(value))


def _date(value):
    try:
        return date.fromisoformat(str(value)).strftime("%d/%m/%Y")
    except ValueError:
        return _value(value)


def _dose(value):
    if not isinstance(value, (float, int)) or not isfinite(value):
        return "—"
    if 0 < value < .0001:
        return "&lt;0,0001"
    return f"{value:.4f}".replace(".", ",")


FIELDS = [
    ("Ka,r (Gy)", "ka_r_gy"), ("PKA (Gy·cm²)", "pka_gy_cm2"),
    ("Escopia (min)", "escopia_min"), ("Eventos", "n_eventos"),
    ("PSD en 1 cm² (Gy)", "psd_1cm2_gy"), ("Área ≥ 3 Gy (cm²)", "area_3gy_cm2"),
]


def _procedure(index, row, group, peak, fields):
    details = [_date(row.get("fecha_procedimiento"))]
    if row.get("hora_inicio"):
        details.append(_value(row["hora_inicio"]))
    if row.get("sala"):
        details.append("Sala " + _value(row["sala"]))
    details.append(f"G{group}" if group else _value(row.get("superficie")))
    dose = row.get("psd_gy")
    bar = ""
    if peak and isinstance(dose, (int, float)) and isfinite(dose) and dose >= 0:
        bar = f'<div class="track" aria-hidden="true"><i style="width:{100*dose/peak:.3f}%"></i></div>'
    cells = "".join(f"<div><dt>{label}</dt><dd>{_value(row.get(key))}</dd></div>" for label, key in fields)
    metrics = f"<dl>{cells}</dl>" if cells else ""
    return f"""<article>
      <div class="case"><div><strong><span class="index">{index:02d}</span>{_value(row.get('procedimiento') or 'Procedimiento')}</strong>
      <small>Caso {_value(row['caso_id'])} · {' · '.join(details)}</small></div>
      <div class="dose"><small>PSD individual</small><b>{_dose(dose)} Gy</b></div></div>
      {bar}{metrics}</article>"""


def render(data, case_id):
    common = data["mapas_sumados_cara_a_cara"]
    groups, rows = data["grupos_por_superficie"], data["procedimientos"]
    label = "PSD acumulada" if common else "Suma de PSD · cota superior"
    total = data["psd_acumulada_gy"] if common else data["suma_psd_gy"]
    explanation = ("La dosis máxima en piel (PSD) se obtiene sumando los mapas punto a punto y tomando "
                   "el máximo del mapa resultante." if common else
                   "Las superficies son incompatibles. Solo se suman los mapas de cada grupo. "
                   "La suma de los máximos individuales es una cota superior y no representa una PSD localizada.")
    start, end = _date(data.get("desde")), _date(data.get("hasta"))
    period = start if start == end else f"{start} – {end}"
    parts = [f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Informe de dosis acumulada · {_value(case_id)}</title><style>{STYLE}</style></head>
    <body><header><div class="brand">Derma<span>Dose</span></div>
    <div class="service">Servicio de Radiofísica Hospitalaria<br>y Protección Radiológica</div></header>
    <h1>Informe de dosis acumulada en piel</h1>
    <div class="row meta"><span>Caso de referencia · <b>{_value(case_id)}</b></span>
    <span>Emisión · {date.today():%d/%m/%Y}</span></div>
    <div class="hero {'' if common else 'bound'}"><div>{label}
    <b class="dose">{_dose(total)} <em>Gy</em></b></div>
    <div>Procedimientos<b>{data['n_procedimientos']:d}</b></div>
    <div>Grupos de superficie<b>{len(groups)}</b></div></div>
    <p><b>Periodo incluido</b> · {period}</p><p>{explanation}</p>
    <h2><span class="number">01</span>Dosis por superficie</h2>
    <table><thead><tr><th>Grupo y superficie</th><th>Casos</th><th>PSD<br>(Gy)</th>
    <th>≥ 2 Gy<br>(cm²)</th><th>≥ 3 Gy<br>(cm²)</th><th>≥ 5 Gy<br>(cm²)</th></tr></thead><tbody>"""]
    membership = {}
    for i, group in enumerate(groups, 1):
        ids = group.get("casos", [])
        membership.update(dict.fromkeys(ids, i))
        areas = "".join(f"<td>{_value(group.get(f'area_{t}gy_cm2'))}</td>" for t in (2, 3, 5))
        parts.append(f"""<tr><td><b>G{i}</b> · {_value(group.get('superficie'))}</td><td>{len(ids)}</td>
                     <td><b>{_dose(group.get('psd_acumulada_gy'))}</b></td>{areas}</tr>""")
    parts.append("</tbody></table><small>Las áreas indican cuánta piel alcanza o supera cada umbral.</small>")
    if common and data.get("hay_mapa"):
        parts.append('<figure><img src="acumulado.png" alt="Mapa de dosis acumulada">'
                     '<figcaption>Distribución de la dosis acumulada en piel</figcaption></figure>')
    parts.append('<h2><span class="number">02</span>Detalle por procedimiento</h2>')
    peak = max((v for r in rows if isinstance(v := r.get("psd_gy"), (int, float)) and isfinite(v)), default=0)
    if peak > 0:
        parts.append(f'<p class="meta">Escala de las barras · 0 a {_dose(peak)} Gy (mayor PSD individual).</p>')
    fields = [(label, key) for label, key in FIELDS if any(key in r for r in rows)]
    for i, row in enumerate(rows, 1):
        parts.append(_procedure(i, row, membership.get(row["caso_id"]), peak, fields))
    if len(fields) != len(FIELDS):
        parts.append("<p class='meta'>El cálculo guardado no incluye todos los indicadores. "
                     "Para actualizarlos, vuelve a calcular la dosis acumulada.</p>")
    parts.append('<footer><span>DermaDose · Uso en investigación, sin validación clínica</span>'
                 '<span>— Dato no disponible</span></footer></body></html>')
    return "".join(parts).encode("utf-8")
