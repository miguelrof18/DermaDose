"""Informe dosimétrico en PDF de un caso: hoja resumen e informe dosimétrico (dos hojas A4).

Se genera a partir de lo que deja el cálculo en la carpeta de resultados
(``resultados.json`` y ``mapa_dosis.npz``) y, si está disponible, del RDSR, del que
se leen la hora y el tipo de cada evento y los totales acumulados (tiempo de
escopia). No depende de nada más que de matplotlib.

    python -m dermadose.informe CARPETA_RESULTADOS [--rdsr RDSR.dcm] [--salida informe.pdf]

Umbrales (Gy, Gy·cm², min) y sus fuentes en ``NIVELES``.
"""
from __future__ import annotations

import json
import math
from datetime import date, datetime
from pathlib import Path

import numpy as np

# Niveles de seguimiento tras el procedimiento (NCRP 168, 2010; OIEA, 2022) y umbral
# de eritema transitorio (Balter et al., Radiology 2010).
NIVELES = {"psd_gy": 3.0, "ka_r_gy": 5.0, "kap_gy_cm2": 500.0, "escopia_min": 60.0}
UMBRAL_PIEL_GY = 2.0
RANGO_RELATIVO = 0.5          # AAPM MPPG 12.a: estimaciones de la PSD rara vez mejores que ±50 %

ROJO = "#b00000"
TINTA = "#111111"
GRIS = "#555555"
FUENTES = ["Times New Roman", "Liberation Serif", "Nimbus Roman", "STIXGeneral", "DejaVu Serif"]
A4 = (8.27, 11.69)
MARGEN = 0.75                 # pulgadas


# ----------------------------------------------------------------- datos
def _num(x, nd=2, unidad=""):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "no disponible"
    s = f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")
    return f"{s} {unidad}".strip()


def _totales_rdsr(path: Path) -> dict:
    """Totales acumulados y cabecera del RDSR; vacío si no se puede leer."""
    try:
        import pydicom
        ds = pydicom.dcmread(str(path), stop_before_pixels=True)
    except Exception:
        return {}
    out = {}
    codigos = {"113730": "escopia_s", "113855": "adquisicion_s", "113731": "imagenes",
               "113725": "ka_r_gy", "113722": "kap_gy_m2"}
    def recorrer(seq, nivel=0):
        for item in seq or []:
            try:
                cv = item.ConceptNameCodeSequence[0].CodeValue
            except Exception:
                cv = None
            if cv in codigos and codigos[cv] not in out and hasattr(item, "MeasuredValueSequence"):
                try:
                    out[codigos[cv]] = float(item.MeasuredValueSequence[0].NumericValue)
                except Exception:
                    pass
            if nivel < 2 and hasattr(item, "ContentSequence"):
                recorrer(item.ContentSequence, nivel + 1)
    recorrer(getattr(ds, "ContentSequence", None))
    for campo, clave in (("PatientID", "paciente"), ("PatientSex", "sexo"), ("PatientAge", "edad"),
                         ("StationName", "estacion"), ("StudyDescription", "estudio")):
        valor = getattr(ds, campo, None)
        if valor not in (None, ""):
            out[clave] = str(valor)
    return out


def _eventos_rdsr(path: Path) -> list[dict]:
    try:
        from dermadose.entrada.rdsr import read_rdsr
        eventos = read_rdsr(path).events
    except Exception:
        return []
    filas = []
    for e in eventos:
        t = None
        if e.timestamp:
            try:
                t = datetime.strptime(str(e.timestamp)[:14], "%Y%m%d%H%M%S")
            except ValueError:
                t = None
        modo = str(e.mode or "")
        escopia = modo in ("P5-06000", "44491008") or "fluoro" in modo.lower()
        filas.append({"uid": e.uid, "t": t, "escopia": escopia, "ka_r_gy": e.ka_r_gy or 0.0,
                      "primario": e.primary_deg, "secundario": e.secondary_deg})
    return filas


def cargar_caso(resultados: Path, rdsr: Path | None = None, equipo: dict | None = None) -> dict:
    resultados = Path(resultados)
    res = json.loads((resultados/"resultados.json").read_text(encoding="utf-8"))
    mapa = np.load(resultados/"mapa_dosis.npz", allow_pickle=False)
    if rdsr is None:
        seleccion = resultados/"seleccion_entrada.json"
        if seleccion.is_file():
            ruta = json.loads(seleccion.read_text(encoding="utf-8")).get("rdsr")
            rdsr = Path(ruta) if ruta and Path(ruta).is_file() else None
    if equipo is None and (resultados/"configuracion_efectiva.json").is_file():
        equipo = json.loads((resultados/"configuracion_efectiva.json").read_text(encoding="utf-8"))
    audit = res.get("audit", {})
    dosis = np.asarray(mapa["dose_gy"], dtype=float)
    area = np.asarray(mapa["area_mm2"], dtype=float)
    plano = dosis.ndim == 2 or mapa["faces"].size == 0          # superficie en rejilla (plano, cilindro)
    caso = {"res": res, "mapa": mapa, "dosis": dosis, "area_mm2": area, "plano": plano,
            "rdsr": _totales_rdsr(rdsr) if rdsr else {}, "eventos": _eventos_rdsr(rdsr) if rdsr else [],
            "equipo": equipo or {}, "audit": audit}
    caso["psd"] = float(res.get("psd_point_gy", np.max(dosis)))
    vecindad = res.get("psd_neighbourhood_1cm2") or {}
    caso["psd_1cm2"] = vecindad.get("dose_gy")
    caso["ka_r"] = caso["rdsr"].get("ka_r_gy", audit.get("accumulated_ka_r_gy", res.get("total_rdsr_ka_r_gy")))
    kap = caso["rdsr"].get("kap_gy_m2", audit.get("accumulated_kap_gy_m2"))
    caso["kap"] = None if kap is None else kap*1e4
    caso["escopia_min"] = caso["rdsr"]["escopia_s"]/60 if "escopia_s" in caso["rdsr"] else None
    d, a = dosis.ravel(), area.ravel()
    caso["areas"] = {u: float(a[d >= u].sum()/100) for u in (1.0, 2.0, 3.0, 5.0)}
    caso["area_irradiada"] = float(a[d > 0].sum()/100)
    return caso


# ----------------------------------------------------------------- figuras
def _vista(caso: dict, direccion, px=2.0):
    """Raster de la vista de la malla desde `direccion` (del paciente al observador)."""
    m = caso["mapa"]
    P, N, D = m["patient_points_mm"], m["normals"], caso["dosis"].ravel()
    v = np.asarray(direccion, float); v /= np.linalg.norm(v)
    derecha = np.cross(-v, [0, 0, 1.0]); derecha /= np.linalg.norm(derecha)
    h, prof, nd, z = P @ derecha, P @ v, N @ v, P[:, 2]
    h0, z0 = h.min() - 6, z.min() - 6
    W, H = int(np.ceil((h.max() + 6 - h0)/px)), int(np.ceil((z.max() + 6 - z0)/px))
    lin = ((z - z0)/px).astype(int)*W + ((h - h0)/px).astype(int)
    from scipy import ndimage
    silueta = np.zeros(H*W, bool); silueta[lin] = True
    silueta = ndimage.binary_fill_holes(ndimage.binary_closing(silueta.reshape(H, W), iterations=2))
    idx = np.where(nd > 0.02)[0]
    orden = idx[np.lexsort((prof[idx], lin[idx]))]
    ultimo = np.r_[lin[orden][1:] != lin[orden][:-1], True]
    sel = orden[ultimo]
    dimg = np.full(H*W, np.nan); simg = np.full(H*W, np.nan)
    dimg[lin[sel]] = D[sel]; simg[lin[sel]] = nd[sel]
    dimg, simg = dimg.reshape(H, W), simg.reshape(H, W)
    if np.isnan(dimg).all():
        return None
    cerca = ndimage.distance_transform_edt(np.isnan(dimg), return_distances=False, return_indices=True)
    dimg, simg = dimg[tuple(cerca)], simg[tuple(cerca)]
    dimg[~silueta] = np.nan; simg[~silueta] = np.nan
    return dimg, simg, (h0, h0 + W*px, z0, z0 + H*px), derecha


def _dibujar_mapa(ax, img, sombra, extent, vmax, titulo=None):
    import matplotlib.pyplot as plt
    from scipy import ndimage
    cmap = plt.get_cmap("cividis")
    rgba = np.zeros(img.shape + (4,))
    s = 0.62 + 0.38*np.nan_to_num(sombra, nan=0) if sombra is not None else np.ones(img.shape)
    rgba[..., :3] = 0.86*s[..., None]
    rgba[..., 3] = ~np.isnan(img)
    con = np.nan_to_num(img) >= 0.02*vmax
    col = cmap(np.clip(np.nan_to_num(img)/vmax, 0, 1)); col[..., :3] *= (0.85 + 0.15*s[..., None])
    rgba[con] = col[con]
    ax.imshow(rgba, origin="lower", extent=extent, interpolation="nearest")
    suave = ndimage.gaussian_filter(np.nan_to_num(img), 0.7)
    X = extent[0] + (np.arange(img.shape[1]) + .5)*(extent[1] - extent[0])/img.shape[1]
    Z = extent[2] + (np.arange(img.shape[0]) + .5)*(extent[3] - extent[2])/img.shape[0]
    plt.rcParams["hatch.color"] = ROJO
    plt.rcParams["hatch.linewidth"] = 0.6
    if suave.max() >= UMBRAL_PIEL_GY:
        ax.contourf(X, Z, suave, levels=[UMBRAL_PIEL_GY, 1e9], colors="none", hatches=["////"], zorder=3)
        ax.contour(X, Z, suave, levels=[UMBRAL_PIEL_GY], colors=ROJO, linewidths=1.2, zorder=4)
    if suave.max() >= NIVELES["psd_gy"]:
        ax.contour(X, Z, suave, levels=[NIVELES["psd_gy"]], colors=ROJO, linewidths=1.2,
                   linestyles="dashed", zorder=4)
    for nivel in (0.5, 1.0):
        if suave.max() >= nivel:
            ax.contour(X, Z, suave, levels=[nivel], colors="white", linewidths=0.6, linestyles="dotted", zorder=4)
    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    for lado in ax.spines.values():
        lado.set_visible(False)
    if titulo:
        ax.set_title(titulo, fontsize=8.5, color=GRIS, pad=2)


def _vistas(caso):
    if caso["plano"]:
        return None
    c = math.cos(math.radians(45))
    vistas = [("Oblicua posterior derecha", [-c, c, 0]), ("Posterior", [0, 1, 0]),
              ("Oblicua posterior izquierda", [c, c, 0])]
    sistema = caso["res"].get("patient_coordinate_system")
    if sistema != "CT_LPS_mm":
        vistas = [("Vista 1", [-c, c, 0]), ("Vista 2", [0, 1, 0]), ("Vista 3", [c, c, 0])]
    out = []
    for nombre, d in vistas:
        r = _vista(caso, d)
        if r is not None:
            out.append((nombre, *r))
    return out


def _barra(fig, rect, vmax):
    import matplotlib.pyplot as plt
    from matplotlib import cm, colors
    cax = fig.add_axes(rect)
    cb = fig.colorbar(cm.ScalarMappable(norm=colors.Normalize(0, vmax), cmap=plt.get_cmap("cividis")), cax=cax)
    cb.outline.set_linewidth(0.4); cb.ax.tick_params(labelsize=7.5, width=0.4, length=2)
    cb.ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    if vmax >= UMBRAL_PIEL_GY:
        cb.ax.axhline(UMBRAL_PIEL_GY, color=ROJO, lw=1.2)
    cb.set_label("Dosis en piel (Gy)", fontsize=8)
    return cb


# ----------------------------------------------------------------- maquetación
class _Hoja:
    """Ayuda para colocar texto y tablas en una hoja A4 midiendo desde arriba, en pulgadas."""

    def __init__(self, fig):
        self.fig, self.y = fig, MARGEN

    def _fy(self, y):
        return 1 - y/A4[1]

    def texto(self, x, texto, size=9.5, peso="normal", color=TINTA, alto=None, ha="left", estilo="normal", y=None):
        self.fig.text(x/A4[0], self._fy(self.y if y is None else y), texto, fontsize=size, fontweight=peso,
                      color=color, ha=ha, va="top", style=estilo)
        if y is None:
            self.y += alto if alto is not None else size*1.45/72

    def parrafo(self, texto, size=9.5, ancho=None, color=TINTA, peso="normal", x=MARGEN):
        import textwrap
        ancho = ancho or (A4[0] - x - MARGEN)
        caracteres = int(ancho*72/(size*0.46))
        lineas = textwrap.wrap(texto, caracteres) or [""]
        for linea in lineas:
            self.texto(x, linea, size=size, color=color, peso=peso)

    def regla(self, grosor=0.6, color=TINTA, espacio=0.06):
        self.fig.add_artist(_linea(self.fig, MARGEN, A4[0] - MARGEN, self.y, grosor, color))
        self.y += espacio

    def seccion(self, titulo):
        self.y += 0.10
        self.texto(MARGEN, titulo, size=11, peso="bold", alto=0.20)
        self.regla(0.4, "#999999", 0.08)

    def tabla(self, filas, columnas, cabecera=None, size=9, alto=0.205, colores=None):
        """columnas: lista de (x_pulgadas, alineación)."""
        if cabecera:
            for (x, ha), t in zip(columnas, cabecera):
                self.texto(x, t, size=size, peso="bold", ha=ha, y=self.y)
            self.y += alto
            self.fig.add_artist(_linea(self.fig, MARGEN, A4[0] - MARGEN, self.y - 0.045, 0.5, TINTA))
        for i, fila in enumerate(filas):
            for j, ((x, ha), t) in enumerate(zip(columnas, fila)):
                color = (colores or {}).get((i, j), TINTA)
                peso = "bold" if color == ROJO else "normal"
                self.texto(x, t, size=size, ha=ha, y=self.y, color=color, peso=peso)
            self.y += alto
            self.fig.add_artist(_linea(self.fig, MARGEN, A4[0] - MARGEN, self.y - 0.045, 0.3, "#bbbbbb"))
        self.y += 0.04


def _linea(fig, x0, x1, y, grosor, color):
    from matplotlib.lines import Line2D
    yy = 1 - y/A4[1]
    return Line2D([x0/A4[0], x1/A4[0]], [yy, yy], transform=fig.transFigure, lw=grosor, color=color)


def _cabecera(h, caso, subtitulo, pagina, n_paginas, informe_id, centro):
    h.texto(MARGEN, centro or "Servicio de Radiofísica Hospitalaria y Protección Radiológica", size=9, color=GRIS)
    h.texto(MARGEN, "Informe dosimétrico de procedimiento intervencionista", size=15, peso="bold", alto=0.27)
    h.texto(MARGEN, subtitulo, size=11, estilo="italic", color=GRIS, alto=0.22)
    yd = MARGEN
    for t in (f"Informe n.º {informe_id}", f"Emitido el {date.today():%d/%m/%Y}", f"Hoja {pagina} de {n_paginas}"):
        h.texto(A4[0] - MARGEN, t, size=9, color=GRIS, ha="right", y=yd)
        yd += 0.17
    h.y += 0.04
    h.regla(0.9, TINTA, 0.12)


def _pie(fig, caso, pagina, n_paginas):
    version = caso["audit"].get("software_version", "")
    fig.text(MARGEN/A4[0], 0.42/A4[1], f"DermaDose {version}. Herramienta de investigación sin validación clínica; "
             "la estimación no sustituye a la valoración del especialista.", fontsize=7.5, color=GRIS, va="bottom")
    fig.text(1 - MARGEN/A4[0], 0.42/A4[1], f"{pagina}/{n_paginas}", fontsize=7.5, color=GRIS, ha="right", va="bottom")
    fig.add_artist(_linea(fig, MARGEN, A4[0] - MARGEN, A4[1] - 0.62, 0.4, "#999999"))


def _valoracion(caso) -> tuple[str, str, bool]:
    psd, ka = caso["psd"], caso["ka_r"] or 0.0
    lo, hi = psd*(1 - RANGO_RELATIVO), psd*(1 + RANGO_RELATIVO)
    base = (f"Dosis pico en piel estimada: {_num(psd)} Gy (rango orientativo {_num(lo, 1)}–{_num(hi, 1)} Gy).")
    if psd >= NIVELES["psd_gy"] or ka >= NIVELES["ka_r_gy"]:
        return (base, "Supera el nivel de seguimiento. Se recomienda seguimiento clínico de la piel irradiada "
                "durante el mes siguiente, informar al paciente y registrar la dosis en la historia clínica.", True)
    if psd >= UMBRAL_PIEL_GY:
        return (base, "Supera el umbral de eritema transitorio (2 Gy) sin alcanzar el nivel de seguimiento (3 Gy). "
                "Registrar la dosis en la historia clínica y valorar el seguimiento del paciente.", True)
    return (base, "Por debajo de 2 Gy: no se esperan efectos deterministas en la piel.", False)


def _datos_procedimiento(caso):
    r, eq = caso["rdsr"], caso["equipo"]
    ev = caso["eventos"]
    tiempos = [e["t"] for e in ev if e["t"]]
    if tiempos:
        ini, fin = min(tiempos), max(tiempos)
        fecha = f"{ini:%d/%m/%Y}, {ini:%H:%M}–{fin:%H:%M} ({(fin - ini).total_seconds()/60:.0f} min)"
    else:
        fecha = "no disponible"
    n_esc = sum(e["escopia"] for e in ev)
    eventos = (f"{len(ev)} ({n_esc} de escopia, {len(ev) - n_esc} de adquisición)" if ev
               else str(caso["res"].get("event_count", "no disponible")))
    perfil = (eq.get("_profile") or {}).get("device", {})
    sala = perfil.get("name") or r.get("estacion") or "no disponible"
    equipo = " ".join(x for x in (eq.get("manufacturer"), eq.get("model")) if x) or "no disponible"
    sexo_edad = " · ".join(x for x in (r.get("sexo"), r.get("edad")) if x) or "no registrado en el RDSR"
    return [("Identificador del paciente", r.get("paciente", "no registrado en el RDSR")),
            ("Sexo · edad", sexo_edad),
            ("Fecha y hora", fecha),
            ("Sala · equipo", f"{sala} · {equipo}"),
            ("Eventos de irradiación", eventos)]


def _indicadores(caso):
    def estado(valor, nivel):
        if valor is None:
            return "—"
        return "Superado" if valor >= nivel else "No superado"
    filas = [("Dosis pico en piel (PSD)", f"{_num(caso['psd'])} Gy", f"{_num(NIVELES['psd_gy'], 0)} Gy",
              estado(caso["psd"], NIVELES["psd_gy"])),
             ("PSD media en 1 cm²", f"{_num(caso['psd_1cm2'])} Gy" if caso["psd_1cm2"] is not None else "no disponible", "—", "—"),
             ("Kerma en el punto de referencia (Ka,r)", f"{_num(caso['ka_r'])} Gy", f"{_num(NIVELES['ka_r_gy'], 0)} Gy",
              estado(caso["ka_r"], NIVELES["ka_r_gy"])),
             ("Producto kerma-área (PKA)", f"{_num(caso['kap'], 1)} Gy·cm²", f"{_num(NIVELES['kap_gy_cm2'], 0)} Gy·cm²",
              estado(caso["kap"], NIVELES["kap_gy_cm2"])),
             ("Tiempo de escopia", f"{_num(caso['escopia_min'], 1)} min", f"{_num(NIVELES['escopia_min'], 0)} min",
              estado(caso["escopia_min"], NIVELES["escopia_min"])),
             ("Piel con dosis ≥ 2 Gy", f"{_num(caso['areas'][2.0], 0)} cm²", "—", "—")]
    colores = {}
    for i, f in enumerate(filas):
        if f[3] == "Superado":
            colores[(i, 1)] = ROJO; colores[(i, 3)] = ROJO
    if caso["areas"][2.0] > 0:
        colores[(5, 1)] = ROJO
    return filas, colores


def _hoja_resumen(pdf, caso, vistas, informe_id, centro):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "Hoja resumen", 1, 2, informe_id, centro)
    h.seccion("Datos del procedimiento")
    h.tabla([[k, v] for k, v in _datos_procedimiento(caso)], [(MARGEN, "left"), (MARGEN + 2.4, "left")])
    h.seccion("Indicadores dosimétricos")
    filas, colores = _indicadores(caso)
    cols = [(MARGEN, "left"), (MARGEN + 3.85, "right"), (MARGEN + 5.0, "right"), (A4[0] - MARGEN, "right")]
    h.tabla(filas, cols, cabecera=["Magnitud", "Valor", "Nivel de seguimiento", "Valoración"], colores=colores)
    h.seccion("Valoración")
    frase, accion, alerta = _valoracion(caso)
    h.parrafo(frase, size=10, peso="bold")
    h.parrafo(accion, size=10, color=ROJO if alerta else TINTA)
    h.y += 0.12
    # Mapa posterior
    alto_mapa = 3.6
    y_mapa = h.y
    vmax = max(caso["psd"], 1e-6)
    if vistas:
        nombre, img, sombra, extent, derecha = next((v for v in vistas if v[0] in ("Posterior", "Vista 2")), vistas[0])
        ancho = alto_mapa*(extent[1] - extent[0])/(extent[3] - extent[2])
        x0 = (A4[0] - ancho)/2 - 0.3
        ax = fig.add_axes([x0/A4[0], 1 - (y_mapa + alto_mapa)/A4[1], ancho/A4[0], alto_mapa/A4[1]])
        _dibujar_mapa(ax, img, sombra, extent, vmax)
        punto = caso["res"].get("psd_point_patient_mm")
        if punto:
            ax.plot(np.dot(punto, derecha), punto[2], "o", ms=5, mfc="white", mec=TINTA, mew=1)
        ax.text(0, -0.01, "Izquierda", transform=ax.transAxes, fontsize=8, color=GRIS, va="top")
        ax.text(1, -0.01, "Derecha", transform=ax.transAxes, fontsize=8, color=GRIS, va="top", ha="right")
        _barra(fig, [(x0 + ancho + 0.25)/A4[0], 1 - (y_mapa + alto_mapa*0.85)/A4[1], 0.12/A4[0], alto_mapa*0.7/A4[1]], vmax)
    else:
        ax = fig.add_axes([MARGEN/A4[0] + 0.15, 1 - (y_mapa + alto_mapa)/A4[1], 0.6, alto_mapa/A4[1]])
        _mapa_plano(ax, caso, vmax)
    h.y = y_mapa + alto_mapa + 0.22
    h.parrafo("Figura 1. Dosis en piel acumulada vista desde detrás del paciente. Rayado y contorno rojos: "
              "piel con 2 Gy o más; contorno discontinuo: 3 Gy; punteado blanco: 0,5 y 1 Gy; círculo: dosis pico.",
              size=8.5, color=GRIS)
    _firmas(fig, h, A4[1] - 1.3)
    _pie(fig, caso, 1, 2)
    pdf.savefig(fig); plt.close(fig)


def _firmas(fig, h, y_f):
    for x, rol in ((MARGEN, "Especialista en Radiofísica Hospitalaria"),
                   (A4[0]/2 + 0.2, "Médico responsable del procedimiento")):
        fig.add_artist(_linea(fig, x, x + 2.9, y_f, 0.5, TINTA))
        h.texto(x, rol, size=8.5, y=y_f + 0.05)
        h.texto(x, "Nombre, n.º de colegiado y fecha", size=8, color=GRIS, y=y_f + 0.22)


def _mapa_plano(ax, caso, vmax):
    m = caso["mapa"]
    filas, cols = np.asarray(m["axis_rows"]), np.asarray(m["axis_columns"])
    img = caso["dosis"]
    extent = (cols.min(), cols.max(), filas.min(), filas.max()) if filas.size and cols.size else (0, img.shape[1], 0, img.shape[0])
    _dibujar_mapa(ax, img, None, extent, vmax)


def _hoja_informe(pdf, caso, vistas, informe_id, centro):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "Informe dosimétrico", 2, 2, informe_id, centro)
    vmax = max(caso["psd"], 1e-6)
    # 1. Distribución
    h.seccion("1. Distribución de la dosis en la piel")
    alto = 2.25
    if vistas:
        anchos = [(v[3][1] - v[3][0])/(v[3][3] - v[3][2])*alto for v in vistas]
        total = sum(anchos) + 0.15*(len(anchos) - 1)
        escala = min(1.0, (A4[0] - 2*MARGEN - 0.7)/total)
        x = MARGEN
        for (nombre, img, sombra, extent, derecha), w in zip(vistas, anchos):
            ax = fig.add_axes([x/A4[0], 1 - (h.y + alto*escala + 0.05)/A4[1], w*escala/A4[0], alto*escala/A4[1]])
            _dibujar_mapa(ax, img, sombra, extent, vmax, titulo=nombre)
            x += w*escala + 0.15
        _barra(fig, [(x + 0.05)/A4[0], 1 - (h.y + alto*escala)/A4[1], 0.1/A4[0], alto*escala*0.85/A4[1]], vmax)
        h.y += alto*escala + 0.22
    h.parrafo("Figura 2. Vistas posterior y oblicuas a 45° de la superficie TC del paciente, con las mismas "
              "isodosis que la figura 1.", size=8.5, color=GRIS)
    # 2. Histograma y evolución
    h.seccion("2. Superficie irradiada y evolución del kerma")
    alto_g = 1.6
    ax1 = fig.add_axes([(MARGEN + 0.45)/A4[0], 1 - (h.y + alto_g)/A4[1], 2.65/A4[0], alto_g/A4[1]])
    d, a = caso["dosis"].ravel(), caso["area_mm2"].ravel()
    u = np.linspace(0, max(d.max(), 1e-6), 300)
    area = np.array([a[d >= x].sum()/100 for x in u])
    ok = area > 0
    ax1.plot(u[ok], area[ok], color=TINTA, lw=1)
    ax1.set_yscale("log")
    ax1.set_ylim(bottom=1)
    if d.max() >= UMBRAL_PIEL_GY:
        ax1.axvline(UMBRAL_PIEL_GY, color=ROJO, lw=0.9)
    ax1.set_xlabel("Dosis en piel D (Gy)", fontsize=8.5); ax1.set_ylabel("Área con dosis ≥ D (cm²)", fontsize=8.5)
    ax2 = fig.add_axes([(MARGEN + 3.85)/A4[0], 1 - (h.y + alto_g)/A4[1], 2.9/A4[0], alto_g/A4[1]])
    ev = [e for e in caso["eventos"] if e["t"] is not None]
    if ev:
        ev.sort(key=lambda e: e["t"])
        t0 = ev[0]["t"]
        tt = np.array([(e["t"] - t0).total_seconds()/60 for e in ev])
        acum = np.cumsum([e["ka_r_gy"] for e in ev])
        ax2.step(np.r_[0, tt], np.r_[0, acum], where="post", color=TINTA, lw=1)
        ax2.set_xlabel("Tiempo desde el primer evento (min)", fontsize=8.5)
    else:
        kar = [e.get("ka_r_gy", 0.0) for e in caso["res"].get("events", [])]
        ax2.step(np.arange(len(kar) + 1), np.r_[0, np.cumsum(kar)], where="post", color=TINTA, lw=1)
        ax2.set_xlabel("Evento", fontsize=8.5)
    ax2.set_ylabel("Ka,r acumulado (Gy)", fontsize=8.5)
    top = ax2.get_ylim()[1]
    for nivel, estilo, txt in ((3.0, "-", "3 Gy: notificación"), (5.0, "--", "5 Gy: seguimiento")):
        if top >= 0.6*nivel:
            ax2.axhline(nivel, color=GRIS, lw=0.7, ls=estilo)
            ax2.text(ax2.get_xlim()[0], nivel, " " + txt, fontsize=7.5, color=GRIS, va="bottom")
    for axx in (ax1, ax2):
        axx.tick_params(labelsize=7.5, width=0.5, length=2.5)
        for s in ("top", "right"):
            axx.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            axx.spines[s].set_linewidth(0.5)
        axx.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    h.y += alto_g + 0.42
    h.parrafo("Figura 3. Izquierda: histograma dosis-área acumulado de la piel. Derecha: kerma en el punto de "
              "referencia acumulado a lo largo del procedimiento.", size=8.5, color=GRIS)
    # 3. Métricas
    h.seccion("3. Métricas de superficie")
    sm = caso["res"].get("surface_metrics", {}).get("irradiated_surface", {})
    ar = caso["areas"]
    cols = [(MARGEN, "left"), (MARGEN + 2.0, "right"), (MARGEN + 2.4, "left"), (MARGEN + 5.1, "right")]
    h.tabla([["Área irradiada", f"{_num(caso['area_irradiada'], 0)} cm²", "Área con dosis ≥ 1 Gy", f"{_num(ar[1.0], 0)} cm²"],
             ["Dosis media (área irradiada)", f"{_num(sm.get('dmean_gy'))} Gy", "Área con dosis ≥ 2 Gy", f"{_num(ar[2.0], 0)} cm²"],
             ["D2 % (área irradiada)", f"{_num(sm.get('d2_percent_gy'))} Gy", "Área con dosis ≥ 3 Gy", f"{_num(ar[3.0], 0)} cm²"]],
            cols, colores={(1, 3): ROJO} if ar[2.0] > 0 else None)
    # 4. Método
    h.seccion("4. Método y limitaciones")
    eq = caso["equipo"]
    T0 = (eq.get("_table_attenuation") or {}).get("t0_reference")
    apoyo = ((caso["res"].get("placement_chain") or {}).get("support_adjustment") or {}).get("support_depth_below_mattress_top_mm")
    texto = ("Dosis de entrada en agua calculada para cada evento del RDSR a partir del kerma en el punto de referencia, "
             "con corrección por inverso del cuadrado, transmisión de la mesa"
             + (f" (T0 = {_num(T0)})" if T0 else "") + " y factores de retrodispersión y conversión tabulados, "
             "y acumulada sobre la superficie TC del paciente. Colocación: "
             + {"marker_reference": "referencia de mesa medida", "estimated_reference": "referencia de mesa estimada"}.get(
                 caso["res"].get("table_placement"), str(caso["res"].get("table_placement") or "no registrada"))
             + (f"; espalda apoyada en la colchoneta (+{apoyo:.0f} mm)" if apoyo else "")
             + ". La incertidumbre de la PSD no está cuantificada; se indica un rango orientativo de ±50 % "
             "(AAPM MPPG 12.a). Los factores de calibración y de mesa no medidos se tratan como supuestos.")
    h.parrafo(texto, size=9)
    # 5. Trazabilidad
    h.seccion("5. Trazabilidad")
    au = caso["audit"]
    corto = lambda s: (s[:12] + "…") if s else "—"
    h.tabla([["Programa", f"DermaDose {au.get('software_version', '—')}", "Configuración", corto(au.get("config_sha256"))],
             ["RDSR (SHA-256)", corto(au.get("rdsr_sha256")), "Superficie (SHA-256)", corto(au.get("mesh_sha256"))]],
            cols, size=8.5, alto=0.19)
    h.y += 0.05
    h.parrafo("Referencias: RD 601/2019 (arts. 4, 12.2 y 15.2); NCRP Report 168 (2010); OIEA, niveles de seguimiento (2022); "
              "AAPM MPPG 12.a (2022); Balter et al., Radiology 2010.", size=8, color=GRIS)
    _pie(fig, caso, 2, 2)
    pdf.savefig(fig); plt.close(fig)


def generar_informe(resultados, *, rdsr=None, salida=None, equipo: dict | None = None,
                    centro: str | None = None) -> Path:
    """Escribe ``informe_dosimetrico.pdf`` (o ``salida``) en la carpeta de resultados."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    resultados = Path(resultados)
    caso = cargar_caso(resultados, Path(rdsr) if rdsr else None, equipo)
    if centro is None:
        dispositivo = (caso["equipo"].get("_profile") or {}).get("device") or {}
        valor = dispositivo.get("institution")
        centro = (valor.get("value") if isinstance(valor, dict) else valor) or None
    vistas = _vistas(caso)
    fecha = next((e["t"] for e in sorted((e for e in caso["eventos"] if e["t"]), key=lambda e: e["t"])), None)
    informe_id = f"DD-{fecha:%Y%m%d}-{(caso['audit'].get('rdsr_sha256') or '000000')[:6]}" if fecha else \
        f"DD-{(caso['audit'].get('rdsr_sha256') or '000000')[:6]}"
    salida = Path(salida) if salida else resultados/"informe_dosimetrico.pdf"
    estilo = {"font.family": "serif", "font.serif": FUENTES, "mathtext.fontset": "stix", "pdf.fonttype": 42,
              "axes.unicode_minus": False}
    with plt.rc_context(estilo), PdfPages(salida) as pdf:
        _hoja_resumen(pdf, caso, vistas, informe_id, centro)
        _hoja_informe(pdf, caso, vistas, informe_id, centro)
        info = pdf.infodict()
        info["Title"] = f"Informe dosimétrico {informe_id}"
        info["Creator"] = f"DermaDose {caso['audit'].get('software_version', '')}"
    return salida


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Genera el informe dosimétrico en PDF de un caso ya calculado.")
    p.add_argument("resultados", type=Path, help="Carpeta con resultados.json y mapa_dosis.npz")
    p.add_argument("--rdsr", type=Path, help="RDSR del caso (por defecto, el de seleccion_entrada.json)")
    p.add_argument("--salida", type=Path)
    p.add_argument("--centro", help="Texto de la primera línea de la cabecera (centro y servicio)")
    a = p.parse_args(argv)
    ruta = generar_informe(a.resultados, rdsr=a.rdsr, salida=a.salida, centro=a.centro)
    print(f"Informe: {ruta}")
    return 0
