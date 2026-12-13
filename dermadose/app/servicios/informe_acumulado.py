"""Informe acumulado A4 según la plantilla del informe de procedimiento."""
from datetime import date
from html import escape
from math import fsum, isfinite

STYLE = """
@page {
 size:A4; margin:19mm 19mm 20mm;
 @bottom-left {content:"DermaDose · Uso en investigación, sin validación clínica";font:8pt "Times New Roman";color:#555}
 @bottom-right {content:"Hoja " counter(page) " de " counter(pages);font:8pt "Times New Roman";color:#555}
}
* {box-sizing:border-box}
html {background:#eceeef;color:#1a1a1a;font:9.5pt/1.22 "Times New Roman",serif;overflow-wrap:anywhere}
body {margin:0 auto;max-width:210mm}
section {padding:19mm;background:white;margin:14px auto;break-before:page}
section:first-child {break-before:auto}
header {display:flex;justify-content:space-between;align-items:start;gap:12px;
        border-bottom:1.2pt solid;padding-bottom:7mm;font-size:10pt;break-after:avoid}
aside {width:52mm;flex-shrink:0;font-size:8pt}
aside div {display:flex;justify-content:space-between;border:.5pt solid #aaa;padding:1pt 4pt;gap:5pt}
aside div+div {border-top:none}
aside span {color:#505050}
h1,h2,h3 {text-transform:uppercase;break-after:avoid}
h1 {text-align:center;font-size:12.5pt;margin:7pt 0 1pt}
h2 {text-align:center;font-size:9pt;font-weight:normal;margin:0 0 9pt}
h3 {font-size:9pt;background:#e6e9ec;padding:3.5pt 5pt;margin:9pt 0 4pt}
dl {display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));margin:0;border-left:.5pt solid #aaa}
dl div {padding:3pt 4pt;border:.5pt solid #aaa;border-left:none}
dl+dl div {border-top:none}
dt {color:#505050;font-size:7.5pt}
dd {margin:1pt 0 0;font-size:9.5pt}
table {border-collapse:collapse;width:100%;font-size:9pt;font-variant-numeric:tabular-nums}
th,td {padding:2.5pt 3pt;text-align:right;border-bottom:.4pt solid #bbb}
th {font-size:8pt;color:#444;font-weight:normal;border-bottom:.7pt solid #222;vertical-align:bottom}
th:first-child,td:first-child {text-align:left}
tbody th {font-size:9pt;color:#1a1a1a;font-weight:bold;border-color:#bbb}
strong {font-size:13pt;margin-left:12pt}
p {margin:5pt 0}
.note,figcaption {font-size:8.5pt;color:#444}
article,figure,tr,dl,.finding {break-inside:avoid}
figure {margin:6pt 0;text-align:center}
img {width:100%;max-height:76mm;object-fit:contain}
.finding {border:.6pt solid #777;padding:6pt 8pt;margin:8pt 0}
article+article {margin-top:12pt}
footer {margin-top:12pt;border-top:.5pt solid #999;padding-top:5pt;font-size:8pt;color:#555}
@media screen and (max-width:780px) {
 section {padding:4vw;margin:8px 0}
 header {flex-wrap:wrap}
 .scroll {overflow-x:auto}
}
@media screen and (max-width:520px) {dl {grid-template-columns:repeat(2,minmax(0,1fr))}}
@media print {
 html,body,section {margin:0;padding:0;max-width:none;background:white}
 * {print-color-adjust:exact;-webkit-print-color-adjust:exact}
 footer {display:none}
}
"""


def _value(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:.5g}".replace(".", ",") if isfinite(value) else "—"
    return escape(str(value))


def _num(value, digits=4):
    if not isinstance(value, (float, int)) or not isfinite(value):
        return "—"
    if 0 < value < 10**-digits:
        return "&lt;" + _num(10**-digits, digits)
    return f"{value:.{digits}f}".replace(".", ",")


def _date(value):
    try:
        return date.fromisoformat(str(value)).strftime("%d/%m/%Y")
    except ValueError:
        return _value(value)


def _total(rows, key, digits):
    values = [r.get(key) for r in rows]
    if not values or any(not isinstance(v, (int, float)) or not isfinite(v) for v in values):
        return "—"
    return _num(fsum(values), digits)


def _fields(*pairs):
    cells = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in pairs)
    return f'<dl style="--n:{len(pairs)}">{cells}</dl>'


def _table(labels, rows):
    head = "".join(f"<th scope='col'>{label}</th>" for label in labels)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _header(case_id, subtitle):
    return f"""<section><header><b>Servicio de Radiofísica Hospitalaria y Protección Radiológica</b>
    <aside><div><span>Fecha de emisión</span>{date.today():%d/%m/%Y}</div>
    <div><span>Caso de referencia</span>{_value(case_id)}</div></aside></header>
    <h1>Informe de dosis acumulada en piel</h1><h2>{subtitle}</h2>"""


def _procedure(i, row, group):
    def val(key):
        return _value(row.get(key))

    def num(key, digits=4):
        return _num(row.get(key), digits)

    equipment = " ".join(val(k) for k in ("fabricante", "modelo") if row.get(k)) or "—"
    interval = "—"
    if all(row.get(k) is not None for k in ("psd_ic95_inf_gy", "psd_ic95_sup_gy")):
        interval = num("psd_ic95_inf_gy") + " – " + num("psd_ic95_sup_gy")
    return "".join([
        f"<article><h3>{i}. {val('procedimiento')} · Caso {val('caso_id')}</h3>",
        _fields(("Fecha y hora", _date(row.get("fecha_procedimiento")) + " " + val("hora_inicio")),
                ("Sala", val("sala")), ("Fabricante y modelo", equipment)),
        _fields(("Región", "Tórax" if row.get("region") == "Chest" else val("region")), ("Superficie", group + " · " + val("superficie")),
                ("Localización de la PSD", val("psd_localizacion"))),
        _fields(("Ka,r (Gy)", num("ka_r_gy")), ("PKA (Gy·cm²)", num("pka_gy_cm2", 2)),
                ("Escopia (min)", num("escopia_min", 2)), ("Eventos", val("n_eventos")),
                ("Series", val("n_series")), ("Imágenes", val("n_imagenes"))),
        _fields(("PSD (Gy)", f"<b>{num('psd_gy')}</b>"), ("Intervalo del 95 % (Gy)", interval),
                ("PSD en 1 cm² (Gy)", num("psd_1cm2_gy")), ("Aporte al máximo (Gy)", num("aporte_maximo_gy"))),
        _fields(("Dosis media (Gy)", num("dosis_media_gy")), ("Piel irradiada (cm²)", num("area_irradiada_cm2", 1)),
                *((f"Área ≥ {t} Gy (cm²)", num(f"area_{t}gy_cm2", 1)) for t in (2, 3, 5))),
        "</article>"])


def render(data, case_id):
    common = data["mapas_sumados_cara_a_cara"]
    groups, rows = data["grupos_por_superficie"], data["procedimientos"]
    membership = {cid: f"G{i}" for i, g in enumerate(groups, 1) for cid in g.get("casos", [])}
    parts = [f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Informe de dosis acumulada · {_value(case_id)}</title><style>{STYLE}</style></head><body>""",
        _header(case_id, "I. Resumen dosimétrico del periodo"),
        "<h3>1. Periodo de estudio</h3>",
        _fields(("Desde", _date(data.get("desde"))), ("Hasta", _date(data.get("hasta"))),
                ("Procedimientos", _value(data.get("n_procedimientos"))), ("Grupos de superficie", len(groups))),
        "<h3>2. Indicadores registrados en el periodo</h3>",
        _fields(("PKA total (Gy·cm²)", _total(rows, "pka_gy_cm2", 2)),
                ("Escopia total (min)", _total(rows, "escopia_min", 2)),
                ("Eventos", _total(rows, "n_eventos", 0)), ("Imágenes", _total(rows, "n_imagenes", 0))),
        "<h3>3. Estimación de la dosis en piel</h3>"]
    if common:
        parts.append(f"<p><b>Dosis máxima acumulada en piel (PSD)</b><strong>{_num(data.get('psd_acumulada_gy'))} Gy</strong></p>")
        parts.append("<p>La PSD acumulada corresponde al máximo de la suma de las dosis en cada elemento de la malla.</p>")
    else:
        parts.append(f"""<div class="finding"><b>Suma de las PSD individuales (cota superior)</b>
        <strong>{_num(data.get('suma_psd_gy'))} Gy</strong>
        <p>Las superficies no son compatibles entre grupos. No se ha estimado una PSD global.
        Cada grupo se ha evaluado de forma independiente.</p></div>""")
    parts.append(_table(["Superficie", "Casos", "PSD<br>(Gy)", "Dosis media<br>(Gy)", "Área irradiada<br>(cm²)",
                         "≥ 2 Gy<br>(cm²)", "≥ 3 Gy<br>(cm²)", "≥ 5 Gy<br>(cm²)"],
                        [[f"G{i} · {_value(g.get('superficie'))}", len(g.get("casos", [])),
                          _num(g.get("psd_acumulada_gy")), _num(g.get("dosis_media_gy")),
                          _num(g.get("area_irradiada_cm2"), 1),
                          *[_num(g.get(f"area_{t}gy_cm2"), 1) for t in (2, 3, 5)]]
                         for i, g in enumerate(groups, 1)]))
    parts.append('<p class="note">La dosis media se pondera por el área de los elementos con dosis positiva. '
                 'Las áreas por umbral se obtienen del mapa acumulado de cada grupo.</p>')
    if common and data.get("hay_mapa"):
        parts.append('<figure><img src="acumulado.png" alt="Distribución de dosis en piel">'
                     '<figcaption>Figura 1. Distribución de la dosis acumulada en piel e isodosis relativas al máximo.</figcaption></figure>')
    parts.append("<h3>4. Contribución de cada procedimiento al máximo de su grupo</h3>")
    parts.append(_table(["Caso", "Fecha", "Procedimiento", "Grupo", "PSD individual<br>(Gy)", "Aporte al máximo<br>(Gy)"],
                        [[_value(r["caso_id"]), _date(r.get("fecha_procedimiento")), _value(r.get("procedimiento")),
                          membership.get(r["caso_id"], "—"), _num(r.get("psd_gy")), _num(r.get("aporte_maximo_gy"))]
                         for r in rows]))
    parts.append('<p class="note">El aporte es la dosis de cada procedimiento en el punto de máxima dosis acumulada '
                 'de su grupo. Este punto puede diferir del máximo individual. Los cálculos se realizan antes del redondeo.</p>')
    if any("aporte_maximo_gy" not in row for row in rows):
        parts.append('<p class="finding">Cálculo anterior sin desglose completo. Para incorporar los nuevos indicadores '
                     'se requiere repetir el cálculo de dosis acumulada.</p>')
    if any(r.get("fecha_procedimiento") is None for r in rows):
        parts.append('<p>El historial incluye procedimientos sin fecha registrada.</p>')
    end = '<footer>DermaDose · Uso en investigación, sin validación clínica.</footer></section>'
    parts.append(end)
    for start in range(0, len(rows), 3):
        parts.append(_header(case_id, "II. Procedimientos individuales"))
        for i, row in enumerate(rows[start:start+3], start + 1):
            parts.append(_procedure(i, row, membership.get(row["caso_id"], "—")))
        parts.append('<p class="note">Ka,r: kerma en aire en el punto de referencia. PKA: producto kerma-área. '
                     'El intervalo del 95 % corresponde a la incertidumbre de la PSD individual. El guion indica un dato no disponible. '
                     'Los totales se presentan únicamente cuando el indicador consta en todos los procedimientos.</p>')
        parts.append(end)
    return "".join(parts + ["</body></html>"]).encode("utf-8")
