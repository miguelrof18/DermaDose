"""Informe dosimétrico en PDF de un caso: hoja resumen e informe dosimétrico (dos hojas A4).

Se genera a partir de lo que deja el cálculo en la carpeta de resultados
(``resultados.json``, ``mapa_dosis.npz`` y ``configuracion_efectiva.json``) y del RDSR
del procedimiento, del que se leen los indicadores registrados por el equipo, la
región anatómica, la intención, el médico que lo realizó y la hora, el tipo y los
pulsos de cada evento. Solo depende de matplotlib y, para el RDSR, de pydicom.

    python -m dermadose.informe CARPETA_RESULTADOS [--rdsr RDSR.dcm] [--salida informe.pdf]
                                [--procedimiento TEXTO] [--servicio TEXTO] [--medico TEXTO]

Contenido, según lo que piden registrar la ICRP (Publicación 85), la SIR (Miller et
al., JVIR 2012), el OIEA (niveles de seguimiento, 2022) y el RD 601/2019 (art. 15.2):
identificación del procedimiento y del equipo, indicadores registrados (PKA, Ka,r,
tiempo de fluoroscopia, imágenes y series de adquisición) y la estimación de la
dosis en piel (dosis pico, su localización y el mapa).
"""
from __future__ import annotations

import json
import math
import textwrap
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import numpy as np

# Niveles de seguimiento tras el procedimiento (OIEA, 2022; NCRP 168, 2010). La dosis pico
# en piel es el indicador principal; los demás solo orientan si no se dispone de ella.
NIVELES = {"psd_gy": 3.0, "ka_r_gy": 5.0, "kap_gy_cm2": 500.0, "escopia_min": 60.0}
UMBRAL_PIEL_GY = 2.0          # eritema transitorio (Balter et al., Radiology 2010)
RANGO_RELATIVO = 0.5          # AAPM MPPG 12.a: estimaciones de la PSD rara vez mejores que ±50 %

# Escala de color del visor HTML (salida/interactive.py y reporting.py).
PALETA = [(0.00, "#2ca25f"), (0.33, "#ffe34d"), (0.67, "#fb8c00"), (1.00, "#d7191c")]
TINTA = "#1a1a1a"
GRIS = "#5f5f5f"
GRIS_CLARO = "#9a9a9a"
FONDO_SECCION = "#e6e9ec"
AVISO = "#a3150f"
CINE = "#fb8c00"
FUENTES = ["Times New Roman", "Liberation Serif", "Nimbus Roman", "STIXGeneral", "DejaVu Serif"]
A4 = (8.27, 11.69)
MARGEN = 0.75                 # pulgadas
ANCHO = A4[0] - 2*MARGEN

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre")
REGIONES = {"chest": "Tórax", "heart": "Corazón", "abdomen": "Abdomen", "pelvis": "Pelvis",
            "head": "Cabeza", "neck": "Cuello", "brain": "Cráneo", "liver": "Hígado",
            "extremity": "Extremidad", "lower limb": "Miembro inferior", "upper limb": "Miembro superior",
            "chest, abdomen and pelvis": "Tórax, abdomen y pelvis", "spine": "Columna"}
INTENCIONES = {"combined diagnostic and therapeutic procedure": "Diagnóstico y terapéutico",
               "diagnostic intent": "Diagnóstico", "therapeutic intent": "Terapéutico"}
NO_CONSTA = "no consta"


# ----------------------------------------------------------------- datos
def _num(x, nd=2, unidad=""):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "no disponible"
    s = f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")
    return f"{s} {unidad}".strip()


def _entero(n):
    return f"{int(n):,}".replace(",", " ")


def _fecha_larga(d):
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _valor(campo):
    """Valor de un campo del perfil, que puede venir como {"value": ..., "source": ...}."""
    return campo.get("value") if isinstance(campo, dict) else campo


def _cmap():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("dermadose", PALETA)


def _leer_rdsr(path: Path | None) -> dict:
    """Totales, cabecera, datos del procedimiento y eventos del RDSR; vacío si no se puede leer."""
    if path is None:
        return {"eventos": []}
    try:
        import pydicom
        ds = pydicom.dcmread(str(path), stop_before_pixels=True)
    except Exception:
        return {"eventos": []}
    out: dict = {"eventos": []}
    totales = {"113730": "escopia_s", "113855": "adquisicion_s", "113731": "fotogramas",
               "113725": "ka_r_gy", "113722": "kap_gy_m2", "113728": "ka_r_escopia_gy",
               "113729": "ka_r_adquisicion_gy", "113726": "kap_escopia_gy_m2", "113727": "kap_adquisicion_gy_m2"}
    regiones, medicos, protocolos = Counter(), [], Counter()

    def codigo(item):
        try:
            return item.ConceptNameCodeSequence[0].CodeValue
        except Exception:
            return None

    def numero(item):
        try:
            return float(item.MeasuredValueSequence[0].NumericValue)
        except Exception:
            return None

    def concepto(item):
        try:
            c = item.ConceptCodeSequence[0]
            return str(c.CodeMeaning), str(c.CodeValue)
        except Exception:
            return None, None

    def evento(item):
        e = {"t": None, "escopia": False, "ka_r_gy": 0.0, "pulsos": None, "duracion_s": None, "protocolo": None}
        for sub in getattr(item, "ContentSequence", None) or []:
            cv = codigo(sub)
            if cv == "113721":
                significado, valor = concepto(sub)
                e["escopia"] = valor in ("P5-06000", "44491008") or "fluoro" in (significado or "").lower()
            elif cv == "111526":
                try:
                    e["t"] = datetime.strptime(str(sub.DateTime)[:14], "%Y%m%d%H%M%S")
                except (AttributeError, ValueError):
                    pass
            elif cv == "113738":
                e["ka_r_gy"] = numero(sub) or 0.0
            elif cv == "113768":
                e["pulsos"] = numero(sub)
            elif cv == "113742":
                e["duracion_s"] = numero(sub)
            elif cv == "125203":
                e["protocolo"] = (getattr(sub, "TextValue", None) or concepto(sub)[0] or "").strip() or None
            elif cv == "123014":
                regiones[concepto(sub)[0]] += 1
            elif cv == "121114":
                nombre = str(getattr(sub, "PersonName", "") or getattr(sub, "TextValue", "") or "").strip()
                if nombre and nombre not in medicos:
                    medicos.append(nombre)
        return e

    def items(seq, nivel=0):
        """Ítems del árbol SR; los eventos y los acumulados se tratan enteros, sin bajar a sus hijos."""
        for item in seq or []:
            yield item
            if nivel < 3 and codigo(item) not in ("113706", "113702", "121058"):
                yield from items(getattr(item, "ContentSequence", None), nivel + 1)

    for item in items(getattr(ds, "ContentSequence", None)):
        cv = codigo(item)
        if cv == "113706":
            out["eventos"].append(evento(item))
        elif cv == "113702":
            for sub in getattr(item, "ContentSequence", None) or []:
                for sub2 in [sub] + list(getattr(sub, "ContentSequence", None) or []):
                    clave = totales.get(codigo(sub2))
                    if clave and clave not in out and numero(sub2) is not None:
                        out[clave] = numero(sub2)
                    if codigo(sub2) == "G-C0E8" and "intencion" not in out:
                        out["intencion"] = concepto(sub2)[0]
        elif cv == "G-C0E8":
            out["intencion"] = concepto(item)[0]
        elif cv == "121058":                                  # Procedure reported > Has Intent
            for sub in getattr(item, "ContentSequence", None) or []:
                if codigo(sub) == "G-C0E8":
                    out["intencion"] = concepto(sub)[0]
        elif cv == "121014":
            out.setdefault("fabricante", str(getattr(item, "TextValue", "") or "").strip() or None)
        elif cv == "121015":
            out.setdefault("modelo", str(getattr(item, "TextValue", "") or "").strip() or None)
    for e in out["eventos"]:
        if not e["escopia"] and e["protocolo"]:
            protocolos[e["protocolo"]] += 1
    out["regiones"] = [r for r, _ in regiones.most_common() if r]
    out["medicos"] = medicos
    out["protocolos"] = [p for p, _ in protocolos.most_common()]
    for campo, clave in (("PatientID", "paciente"), ("PatientSex", "sexo"), ("PatientAge", "edad"),
                         ("StationName", "estacion"), ("StudyDescription", "estudio"),
                         ("PerformedProcedureStepDescription", "estudio"),
                         ("Manufacturer", "fabricante"), ("ManufacturerModelName", "modelo"),
                         ("DeviceSerialNumber", "serie"), ("SoftwareVersions", "software"),
                         ("InstitutionName", "institucion"), ("InstitutionalDepartmentName", "departamento"),
                         ("PerformingPhysicianName", "medico_cabecera")):
        valor = getattr(ds, campo, None)
        if valor not in (None, "") and not out.get(clave):
            out[clave] = " ".join(valor) if isinstance(valor, (list, tuple)) or type(valor).__name__ == "MultiValue" \
                else str(valor)
    return out


def cargar_caso(resultados: Path, rdsr: Path | None = None, equipo: dict | None = None) -> dict:
    resultados = Path(resultados)
    res = json.loads((resultados/"resultados.json").read_text(encoding="utf-8"))
    mapa = np.load(resultados/"mapa_dosis.npz", allow_pickle=False)
    seleccion = {}
    if (resultados/"seleccion_entrada.json").is_file():
        seleccion = json.loads((resultados/"seleccion_entrada.json").read_text(encoding="utf-8"))
    if rdsr is None:
        ruta = seleccion.get("rdsr")
        rdsr = Path(ruta) if ruta and Path(ruta).is_file() else None
    if rdsr is None and len(dcm := sorted(resultados.glob("*.dcm"))) == 1:
        rdsr = dcm[0]                                       # demo: el RDSR sintético queda junto a los resultados
    if equipo is None and (resultados/"configuracion_efectiva.json").is_file():
        equipo = json.loads((resultados/"configuracion_efectiva.json").read_text(encoding="utf-8"))
    audit = res.get("audit", {})
    dosis = np.asarray(mapa["dose_gy"], dtype=float)
    area = np.asarray(mapa["area_mm2"], dtype=float)
    plano = dosis.ndim == 2 or mapa["faces"].size == 0          # superficie en rejilla (plano, cilindro)
    datos = _leer_rdsr(rdsr)
    caso = {"res": res, "mapa": mapa, "dosis": dosis, "area_mm2": area, "plano": plano,
            "rdsr": datos, "eventos": datos["eventos"], "equipo": equipo or {}, "audit": audit,
            "seleccion": seleccion}
    caso["psd"] = float(res.get("psd_point_gy", np.max(dosis)))
    vecindad = res.get("psd_neighbourhood_1cm2") or {}
    caso["psd_1cm2"] = vecindad.get("dose_gy")
    caso["ka_r"] = datos.get("ka_r_gy", audit.get("accumulated_ka_r_gy", res.get("total_rdsr_ka_r_gy")))
    kap = datos.get("kap_gy_m2", audit.get("accumulated_kap_gy_m2"))
    caso["kap"] = None if kap is None else kap*1e4
    caso["escopia_min"] = datos["escopia_s"]/60 if "escopia_s" in datos else None
    d, a = dosis.ravel(), area.ravel()
    caso["areas"] = {u: float(a[d >= u].sum()/100) for u in (1.0, 2.0, 3.0, 5.0)}
    caso["area_irradiada"] = float(a[d > 0].sum()/100)
    adq = [e for e in caso["eventos"] if not e["escopia"]]
    caso["series"] = len(adq) if caso["eventos"] else None
    pulsos = [e["pulsos"] for e in adq]
    caso["imagenes"] = int(sum(pulsos)) if adq and all(p is not None for p in pulsos) else None
    caso["localizacion"] = _localizacion(caso)
    return caso


def _localizacion(caso):
    """Cara del cuerpo y posición de la dosis pico respecto al anclaje de hombros, si existe."""
    res, m = caso["res"], caso["mapa"]
    punto = res.get("psd_point_patient_mm")
    if caso["plano"] or not punto or res.get("patient_coordinate_system") != "CT_LPS_mm":
        return None
    P, N = np.asarray(m["patient_points_mm"], float), np.asarray(m["normals"], float)
    p = np.asarray(punto, float)
    n = N[int(np.argmin(((P - p)**2).sum(1)))]
    if n[1] >= 0.5:
        cara = "Espalda"
    elif n[1] <= -0.5:
        cara = "Cara anterior del tronco"
    else:
        cara = "Costado izquierdo" if n[0] > 0 else "Costado derecho"
    ancla = res.get("registration_anchor_patient_mm")
    hombros = ancla is not None and res.get("registration_anchor_definition") == "posterior_shoulder_midline"
    medio_x = float(ancla[0]) if hombros else float((P[:, 0].min() + P[:, 0].max())/2)
    dx = p[0] - medio_x                                    # LPS: +x hacia la izquierda del paciente
    lado = "" if abs(dx) < 30 else (" izquierda" if dx > 0 else " derecha")
    out = {"cara": cara, "dx_cm": abs(dx)/10, "lado": lado.strip(), "hombros": hombros,
           "ancla": [float(v) for v in ancla] if hombros else None}
    detalle = []
    if lado:
        detalle.append(f"{abs(dx)/10:.0f} cm a la{lado} de la línea media")
    else:
        detalle.append("sobre la línea media")
    region = ""
    if hombros:
        dz = float(ancla[2]) - p[2]                       # LPS: +z hacia la cabeza
        out["dz_cm"] = dz/10
        detalle.append(f"{dz/10:.0f} cm por debajo de la línea de los hombros" if dz >= 0
                       else f"{-dz/10:.0f} cm por encima de la línea de los hombros")
        if cara == "Espalda":
            region = ("región dorsal alta" if dz < 200 else "región dorsal media" if dz < 320
                      else "región dorsolumbar" if dz < 420 else "región lumbar")
    out["texto"] = cara + (f", {region}{lado}" if region else "")
    out["detalle"] = "; ".join(detalle)
    return out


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
    """Dosis con la escala del visor; la piel sin dosis queda en gris sombreado."""
    import matplotlib.pyplot as plt
    from scipy import ndimage
    cmap = _cmap()
    rgba = np.zeros(img.shape + (4,))
    s = 0.62 + 0.38*np.nan_to_num(sombra, nan=0) if sombra is not None else np.ones(img.shape)
    rgba[..., :3] = 0.84*s[..., None]
    rgba[..., 3] = ~np.isnan(img)
    con = np.nan_to_num(img) > 0
    col = cmap(np.clip(np.nan_to_num(img)/vmax, 0, 1)); col[..., :3] *= (0.80 + 0.20*s[..., None])
    rgba[con] = col[con]
    ax.imshow(rgba, origin="lower", extent=extent, interpolation="nearest")
    suave = ndimage.gaussian_filter(np.nan_to_num(img), 0.7)
    X = extent[0] + (np.arange(img.shape[1]) + .5)*(extent[1] - extent[0])/img.shape[1]
    Z = extent[2] + (np.arange(img.shape[0]) + .5)*(extent[3] - extent[2])/img.shape[0]
    with plt.rc_context({"hatch.color": TINTA, "hatch.linewidth": 0.5}):
        if suave.max() >= UMBRAL_PIEL_GY:
            ax.contourf(X, Z, suave, levels=[UMBRAL_PIEL_GY, 1e9], colors="none", hatches=["////"], zorder=3)
            ax.contour(X, Z, suave, levels=[UMBRAL_PIEL_GY], colors=TINTA, linewidths=1.1, zorder=4)
    if suave.max() >= NIVELES["psd_gy"]:
        ax.contour(X, Z, suave, levels=[NIVELES["psd_gy"]], colors=TINTA, linewidths=1.1,
                   linestyles="dashed", zorder=4)
    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    for lado in ax.spines.values():
        lado.set_visible(False)
    if titulo:
        ax.set_title(titulo, fontsize=8.5, color=GRIS, pad=3)


def _vistas(caso):
    if caso["plano"]:
        return None
    c = math.cos(math.radians(45))
    vistas = [("Oblicua posterior derecha", [-c, c, 0]), ("Posterior", [0, 1, 0]),
              ("Oblicua posterior izquierda", [c, c, 0])]
    if caso["res"].get("patient_coordinate_system") != "CT_LPS_mm":
        vistas = [("Vista 1", [-c, c, 0]), ("Vista 2", [0, 1, 0]), ("Vista 3", [c, c, 0])]
    out = []
    for nombre, d in vistas:
        r = _vista(caso, d)
        if r is not None:
            out.append((nombre, *r))
    return out


def _barra(fig, rect, vmax, etiqueta="Dosis en piel (Gy)"):
    import matplotlib.pyplot as plt
    from matplotlib import cm, colors
    cax = fig.add_axes(rect)
    cb = fig.colorbar(cm.ScalarMappable(norm=colors.Normalize(0, vmax), cmap=_cmap()), cax=cax)
    cb.outline.set_linewidth(0.4); cb.ax.tick_params(labelsize=7.5, width=0.4, length=2)
    cb.ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    for nivel, estilo in ((UMBRAL_PIEL_GY, "-"), (NIVELES["psd_gy"], "--")):
        if vmax >= nivel:
            cb.ax.axhline(nivel, color=TINTA, lw=1.0, ls=estilo)
    cb.set_label(etiqueta, fontsize=8)
    return cb


def _mapa_plano(ax, caso, vmax):
    m = caso["mapa"]
    filas, cols = np.asarray(m["axis_rows"]), np.asarray(m["axis_columns"])
    img = caso["dosis"]
    extent = (cols.min(), cols.max(), filas.min(), filas.max()) if filas.size and cols.size else \
        (0, img.shape[1], 0, img.shape[0])
    _dibujar_mapa(ax, img, None, extent, vmax)


def _ejes_finos(ax):
    import matplotlib.pyplot as plt
    ax.tick_params(labelsize=7.5, width=0.5, length=2.5, color=GRIS)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_linewidth(0.5); ax.spines[s].set_color(GRIS)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))


def _figura_hda(ax, caso):
    """Histograma dosis-área acumulado, relleno con la escala de color de la dosis."""
    import matplotlib.pyplot as plt
    d, a = caso["dosis"].ravel(), caso["area_mm2"].ravel()
    vmax = max(d.max(), 1e-6)
    u = np.linspace(0, vmax, 300)
    orden = np.argsort(d)
    acumulada = np.cumsum(a[orden][::-1])[::-1]/100           # área con dosis ≥ d[orden[i]]
    area = np.interp(u, d[orden], acumulada, left=acumulada[0], right=0)
    area = np.where(u <= d.max(), np.maximum(area, a[orden][-1]/100), 0)
    ok = area >= 1
    ax.set_yscale("log"); ax.set_ylim(1, max(area.max()*2.5, 10)); ax.set_xlim(0, vmax*1.04)
    relleno = ax.fill_between(u[ok], 1, area[ok], color="none", lw=0)
    malla = ax.pcolormesh(u, [1, ax.get_ylim()[1]], u[None, :-1]/vmax, cmap=_cmap(), vmin=0, vmax=1,
                          shading="flat", rasterized=True)
    malla.set_clip_path(relleno.get_paths()[0], transform=ax.transData)
    ax.plot(u[ok], area[ok], color=TINTA, lw=0.9)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    if vmax >= UMBRAL_PIEL_GY:
        ax.axvline(UMBRAL_PIEL_GY, color=TINTA, lw=0.8, ls="-")
        ax.text(UMBRAL_PIEL_GY, 1.15, " 2 Gy", fontsize=7.5, color=TINTA, va="bottom")
    irr = caso["area_irradiada"]
    ax.text(0.97, 0.95, f"Área irradiada: {_num(irr, 0)} cm²\nÁrea ≥ 2 Gy: {_num(caso['areas'][2.0], 0)} cm²",
            transform=ax.transAxes, fontsize=7.5, color=GRIS, ha="right", va="top", linespacing=1.4)
    ax.set_xlabel("Dosis en piel, D (Gy)", fontsize=8.5)
    ax.set_ylabel("Área con dosis ≥ D (cm²)", fontsize=8.5)
    ax.set_title("Histograma dosis-área", fontsize=9, loc="left", color=TINTA, pad=4)
    _ejes_finos(ax)


def _figura_kerma(ax, tira, caso):
    """Ka,r acumulado frente al tiempo; las series de adquisición se marcan sobre la curva y en la tira."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    ev = sorted((e for e in caso["eventos"] if e["t"] is not None), key=lambda e: e["t"])
    if ev:
        t0 = ev[0]["t"]
        tt = np.array([(e["t"] - t0).total_seconds()/60 for e in ev])
        dur = np.array([(e["duracion_s"] or 0)/60 for e in ev])
        fin = np.maximum(tt + dur, tt)
        etiqueta_x = "Tiempo desde el inicio (min)"
    else:
        ev = [dict(e, escopia=True, duracion_s=0) for e in caso["res"].get("events", [])]
        tt = np.arange(len(ev), dtype=float); fin = tt + 1; dur = np.ones(len(ev))
        etiqueta_x = "Evento"
    if not ev:
        ax.text(0.5, 0.5, "Sin eventos con hora en el RDSR", transform=ax.transAxes, ha="center", fontsize=8)
        tira.set_axis_off(); return
    kar = np.array([e.get("ka_r_gy") or 0.0 for e in ev])
    antes = np.r_[0, np.cumsum(kar)[:-1]]
    despues = np.cumsum(kar)
    x = np.ravel(np.column_stack([tt, fin])); y = np.ravel(np.column_stack([antes, despues]))
    x = np.r_[0, x]; y = np.r_[0, y]
    ax.fill_between(x, 0, y, color="#d5dade", lw=0)
    ax.plot(x, y, color=TINTA, lw=1.0)
    cine = np.array([not e["escopia"] for e in ev])
    if cine.any():
        ax.scatter(fin[cine], despues[cine], s=16, color=CINE, edgecolor=TINTA, linewidth=0.4, zorder=3)
    total = despues[-1]
    ax.annotate(f"{_num(total)} Gy", (fin[-1], total), xytext=(4, 0), textcoords="offset points",
                fontsize=8, color=TINTA, va="center")
    top = max(total*1.25, 0.1)
    for nivel, estilo, txt in ((3.0, ":", "3 Gy"), (5.0, "--", "5 Gy · nivel de seguimiento")):
        if total >= 0.6*nivel:
            ax.axhline(nivel, color=GRIS, lw=0.7, ls=estilo)
            ax.text(0, nivel, " " + txt, fontsize=7, color=GRIS, va="bottom")
            top = max(top, nivel*1.1)
    ax.set_ylim(0, top); ax.set_xlim(0, fin[-1]*1.1 + 1e-9)
    ax.set_ylabel("Ka,r acumulado (Gy)", fontsize=8.5)
    ax.set_title("Evolución del Ka,r", fontsize=9, loc="left", color=TINTA, pad=4)
    ax.tick_params(labelbottom=False)
    _ejes_finos(ax)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    ancho_min = (fin[-1] or 1)*0.003
    for i in range(len(ev)):
        tira.broken_barh([(tt[i], max(dur[i], ancho_min))], (0.15 if cine[i] else 0.2, 0.7 if cine[i] else 0.6),
                         color=CINE if cine[i] else "#8c949b", lw=0)
    tira.set_xlim(ax.get_xlim()); tira.set_ylim(0, 1); tira.set_yticks([])
    _ejes_finos(tira); tira.spines["left"].set_visible(False)
    tira.set_xlabel(etiqueta_x, fontsize=8.5)
    ax.legend(handles=[Patch(color="#8c949b", label="Escopia"),
                       Line2D([], [], marker="o", ls="", color=CINE, mec=TINTA, mew=0.4, ms=4.5,
                              label="Serie de adquisición")],
              loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, fontsize=7, frameon=False,
              handlelength=1.0, borderaxespad=0.1, columnspacing=0.8, handletextpad=0.4)


# ----------------------------------------------------------------- maquetación
class _Hoja:
    """Coloca texto, recuadros y tablas en una hoja A4 midiendo desde arriba, en pulgadas."""

    def __init__(self, fig):
        self.fig, self.y = fig, MARGEN

    def _fy(self, y):
        return 1 - y/A4[1]

    def texto(self, x, texto, size=9.5, peso="normal", color=TINTA, alto=None, ha="left", estilo="normal",
              y=None, va="top"):
        self.fig.text(x/A4[0], self._fy(self.y if y is None else y), texto, fontsize=size, fontweight=peso,
                      color=color, ha=ha, va=va, style=estilo)
        if y is None:
            self.y += alto if alto is not None else size*1.45/72

    def parrafo(self, texto, size=9.5, ancho=None, color=TINTA, peso="normal", x=MARGEN, interlinea=1.45,
                estilo="normal"):
        ancho = ancho or (A4[0] - x - MARGEN)
        caracteres = int(ancho*72/(size*0.47))
        for linea in textwrap.wrap(texto, caracteres) or [""]:
            self.texto(x, linea, size=size, color=color, peso=peso, alto=size*interlinea/72, estilo=estilo)

    def rect(self, x, y, w, h, borde=GRIS_CLARO, fondo="none", grosor=0.5):
        from matplotlib.patches import Rectangle
        return self.fig.add_artist(Rectangle((x/A4[0], 1 - (y + h)/A4[1]), w/A4[0], h/A4[1],
                                             transform=self.fig.transFigure, facecolor=fondo, edgecolor=borde,
                                             lw=grosor))

    def seccion(self, titulo):
        self.y += 0.10
        self.rect(MARGEN, self.y, ANCHO, 0.24, borde="none", fondo=FONDO_SECCION)
        self.texto(MARGEN + 0.08, titulo.upper(), size=9, peso="bold", y=self.y + 0.12, va="center")
        self.y += 0.30

    def campos(self, filas, alto=0.40):
        """Rejilla de formulario: cada fila es una lista de (etiqueta, valor, fracción del ancho)."""
        for fila in filas:
            x = MARGEN
            for etiqueta, valor, frac in fila:
                w = ANCHO*frac
                self.rect(x, self.y, w, alto, borde="#b5b5b5", grosor=0.45)
                self.texto(x + 0.06, etiqueta.upper(), size=6.5, color=GRIS, y=self.y + 0.05)
                valor = str(valor)
                size = 9.5
                while size > 7 and len(valor) > int((w - 0.12)*72/(size*0.47)):
                    size -= 0.5
                self.texto(x + 0.06, valor, size=size, y=self.y + 0.175)
                x += w
            self.y += alto

    def tabla(self, filas, columnas, cabecera=None, size=9, alto=0.215, negritas=None, colores=None):
        """columnas: lista de (x_pulgadas, alineación)."""
        if cabecera:
            for (x, ha), t in zip(columnas, cabecera):
                self.texto(x, t, size=7.5, color=GRIS, ha=ha, y=self.y)
            self.y += 0.19
            self.fig.add_artist(_linea(self.fig, MARGEN, A4[0] - MARGEN, self.y - 0.035, 0.6, TINTA))
        for i, fila in enumerate(filas):
            for j, ((x, ha), t) in enumerate(zip(columnas, fila)):
                color = (colores or {}).get((i, j), TINTA)
                peso = "bold" if (i, j) in (negritas or set()) else "normal"
                self.texto(x, t, size=size, ha=ha, y=self.y, color=color, peso=peso)
            self.y += alto
            self.fig.add_artist(_linea(self.fig, MARGEN, A4[0] - MARGEN, self.y - 0.04, 0.3, "#c4c4c4"))
        self.y += 0.03


def _linea(fig, x0, x1, y, grosor, color, estilo="-"):
    from matplotlib.lines import Line2D
    yy = 1 - y/A4[1]
    return Line2D([x0/A4[0], x1/A4[0]], [yy, yy], transform=fig.transFigure, lw=grosor, color=color, ls=estilo)


def _cabecera(h, caso, subtitulo, pagina, informe_id, centro, n_paginas=2):
    centro = centro or "Servicio de Radiofísica Hospitalaria y Protección Radiológica"
    h.texto(MARGEN, centro, size=10, peso="bold", alto=0.19)
    h.texto(MARGEN, "Unidad de Dosimetría de Pacientes", size=8.5, color=GRIS, alto=0.15)
    xr, w = A4[0] - MARGEN - 2.05, 2.05
    for i, (k, v) in enumerate((("N.º de informe", informe_id), ("Fecha de emisión", f"{date.today():%d/%m/%Y}"),
                                ("Hoja", f"{pagina} de {n_paginas}"))):
        yy = MARGEN - 0.04 + i*0.19
        h.rect(xr, yy, w, 0.19, borde="#b5b5b5", grosor=0.45)
        h.texto(xr + 0.06, k, size=7.5, color=GRIS, y=yy + 0.095, va="center")
        h.texto(xr + w - 0.06, v, size=8.5, ha="right", y=yy + 0.095, va="center")
    h.y = MARGEN + 0.68
    h.fig.add_artist(_linea(h.fig, MARGEN, A4[0] - MARGEN, h.y, 1.2, TINTA))
    h.y += 0.14
    h.texto(A4[0]/2, "INFORME DOSIMÉTRICO DE PROCEDIMIENTO INTERVENCIONISTA", size=12.5, peso="bold", ha="center",
            alto=0.24)
    h.texto(A4[0]/2, subtitulo, size=10, estilo="italic", color=GRIS, ha="center", alto=0.16)


def _pie(fig, caso, pagina, n_paginas=2):
    version = caso["audit"].get("software_version", "")
    fig.add_artist(_linea(fig, MARGEN, A4[0] - MARGEN, A4[1] - 0.62, 0.4, GRIS_CLARO))
    fig.text(MARGEN/A4[0], 0.44/A4[1], f"Estimación calculada con DermaDose {version}, programa de investigación sin "
             "validación clínica. No sustituye a la valoración clínica del paciente.", fontsize=7, color=GRIS,
             va="bottom", style="italic")
    fig.text(1 - MARGEN/A4[0], 0.44/A4[1], f"Hoja {pagina} de {n_paginas}", fontsize=7, color=GRIS, ha="right",
             va="bottom")


def _valoracion(caso) -> tuple[str, str, bool]:
    """Frase con la PSD, recomendación y si conviene avisar (PSD ≥ 2 Gy). Seguimiento solo con PSD ≥ 3 Gy."""
    psd = caso["psd"]
    lo, hi = psd*(1 - RANGO_RELATIVO), psd*(1 + RANGO_RELATIVO)
    base = f"Dosis pico en piel estimada: {_num(psd)} Gy (rango orientativo {_num(lo)} – {_num(hi)} Gy)."
    if psd >= NIVELES["psd_gy"]:
        return (base, "Supera el nivel de seguimiento de 3 Gy. Se recomienda informar al paciente, dejar constancia "
                "de la dosis en la historia clínica y revisar la piel de la zona irradiada durante el mes siguiente "
                "al procedimiento.", True)
    if psd >= UMBRAL_PIEL_GY:
        return (base, "Supera el umbral de eritema transitorio (2 Gy) sin alcanzar el nivel de seguimiento (3 Gy). "
                "Conviene dejar constancia de la dosis en la historia clínica y explicar al paciente qué signos "
                "debe vigilar en la piel.", True)
    return (base, "Por debajo de 2 Gy en toda la piel: no se esperan reacciones tisulares y no procede seguimiento "
            "por este motivo.", False)


def _texto(v):
    return v if v not in (None, "") else NO_CONSTA


def _identificacion(caso, datos):
    r, ev = caso["rdsr"], caso["eventos"]
    tiempos = sorted(e["t"] for e in ev if e["t"])
    fecha = f"{tiempos[0]:%d/%m/%Y}" if tiempos else NO_CONSTA
    horas = f"{tiempos[0]:%H:%M} a {tiempos[-1]:%H:%M}" if tiempos else NO_CONSTA
    sexo = {"M": "Varón", "F": "Mujer", "O": "Otro"}.get(r.get("sexo", ""), r.get("sexo"))
    edad = r.get("edad")
    if edad and edad[:-1].isdigit():
        edad = f"{int(edad[:-1])} " + {"Y": "años", "M": "meses", "W": "semanas", "D": "días"}.get(edad[-1], "")
    regiones = ", ".join(REGIONES.get(x.lower(), x) for x in r.get("regiones", [])) or None
    intencion = INTENCIONES.get((r.get("intencion") or "").lower(), r.get("intencion"))
    procedimiento = datos.get("procedimiento") or r.get("estudio")
    if not procedimiento:
        partes = [intencion and f"{intencion}", r.get("protocolos") and "protocolo " + r["protocolos"][0]]
        procedimiento = "; ".join(p for p in partes if p) or None
    perfil = (caso["equipo"].get("_profile") or {}).get("device") or {}
    servicio = datos.get("servicio") or _valor(perfil.get("service")) or r.get("departamento")
    medico = datos.get("medico") or ", ".join(r.get("medicos", [])) or r.get("medico_cabecera")
    return [[("Identificación del paciente", _texto(r.get("paciente")), 0.34), ("Sexo", _texto(sexo), 0.16),
             ("Edad", _texto(edad), 0.14), ("Fecha", fecha, 0.16), ("Hora", horas, 0.20)],
            [("Tipo de procedimiento", _texto(procedimiento), 0.50), ("Región anatómica", _texto(regiones), 0.20),
             ("Intención", _texto(intencion), 0.30)],
            [("Servicio", _texto(servicio), 0.34), ("Profesional responsable", _texto(medico), 0.66)]]


def _equipo(caso):
    r, eq = caso["rdsr"], caso["equipo"]
    perfil = (eq.get("_profile") or {}).get("device") or {}
    fabricante = _valor(perfil.get("manufacturer")) or eq.get("manufacturer") or r.get("fabricante")
    modelo = _valor(perfil.get("model")) or eq.get("model") or r.get("modelo")
    sala = r.get("estacion") or _valor(perfil.get("name"))
    tubo = (_valor(perfil.get("tube")) or (eq.get("tube_characterization") or {}).get("model")
            or (eq.get("azurion_profile") or {}).get("tube_model"))
    version = caso["audit"].get("software_version", "")
    return [[("Fabricante y modelo", _texto(" ".join(x for x in (fabricante, modelo) if x)), 0.34),
             ("Sala", _texto(sala), 0.24), ("N.º de serie", _texto(r.get("serie")), 0.14),
             ("Tubo de rayos X", _texto(tubo), 0.28)],
            [("Versión del software del equipo", _texto(r.get("software")) if r.get("software") else "no consta en el RDSR",
              0.34), ("Origen de los datos", "Informe estructurado de dosis (RDSR)" if r.get("eventos") else
              "Datos de los eventos", 0.38), ("Cálculo de la dosis en piel", f"DermaDose {version}", 0.28)]]


def _indicadores(caso):
    r = caso["rdsr"]
    def par(a, b, nd, factor=1.0):
        if a is None or b is None:
            return "—"
        return f"{_num(a*factor, nd)} / {_num(b*factor, nd)}"
    filas = [
        ("Producto kerma-área (PKA)", _num(caso["kap"], 1, "Gy·cm²"),
         par(r.get("kap_escopia_gy_m2"), r.get("kap_adquisicion_gy_m2"), 1, 1e4), f"{_num(NIVELES['kap_gy_cm2'], 0)} Gy·cm²"),
        ("Kerma en el punto de referencia (Ka,r)", _num(caso["ka_r"], 2, "Gy"),
         par(r.get("ka_r_escopia_gy"), r.get("ka_r_adquisicion_gy"), 2), f"{_num(NIVELES['ka_r_gy'], 0)} Gy"),
        ("Tiempo de fluoroscopia", _num(caso["escopia_min"], 1, "min"),
         f"adquisición: {_num(r['adquisicion_s']/60, 1)} min" if r.get("adquisicion_s") is not None else "—",
         f"{_num(NIVELES['escopia_min'], 0)} min"),
        ("Imágenes adquiridas", _entero(caso["imagenes"]) if caso["imagenes"] is not None else NO_CONSTA,
         f"{_entero(r['fotogramas'])} fotogramas en total" if r.get("fotogramas") is not None else "—", "—"),
        ("Series de adquisición", str(caso["series"]) if caso["series"] is not None else NO_CONSTA,
         f"{len(caso['eventos'])} eventos de irradiación" if caso["eventos"] else "—", "—"),
    ]
    colores, negritas = {}, set()
    for i, (valor, nivel) in enumerate(((caso["kap"], NIVELES["kap_gy_cm2"]), (caso["ka_r"], NIVELES["ka_r_gy"]),
                                         (caso["escopia_min"], NIVELES["escopia_min"]))):
        if valor is not None and valor >= nivel:
            colores[(i, 1)] = AVISO; negritas.add((i, 1))
    return filas, colores, negritas


def _estimacion(caso):
    lo, hi = caso["psd"]*(1 - RANGO_RELATIVO), caso["psd"]*(1 + RANGO_RELATIVO)
    loc = caso["localizacion"]
    sm = caso["res"].get("surface_metrics", {}).get("irradiated_surface", {})
    filas = [("Dosis pico en piel (PSD)", f"{_num(caso['psd'])} Gy"),
             ("Rango orientativo (±50 %)", f"{_num(lo, 2)} – {_num(hi, 2)} Gy"),
             ("PSD promediada en 1 cm²", _num(caso["psd_1cm2"], 2, "Gy") if caso["psd_1cm2"] is not None else NO_CONSTA),
             ("Localización de la PSD", loc["texto"] if loc else NO_CONSTA),
             ("", loc["detalle"] if loc else ""),
             ("Superficie irradiada", f"{_num(caso['area_irradiada'], 0)} cm²"),
             ("Dosis media en esa superficie", _num(sm.get("dmean_gy"), 2, "Gy")),
             ("Piel con 2 Gy o más", f"{_num(caso['areas'][2.0], 0)} cm²"),
             ("Piel con 3 Gy o más", f"{_num(caso['areas'][3.0], 0)} cm²")]
    return filas


def _mapa_posterior(fig, h, caso, vistas, x0, y0, alto, ancho_max):
    """Vista posterior con la escala del visor, el punto de la PSD y las líneas de referencia."""
    vmax = max(caso["psd"], 1e-6)
    if vistas:
        nombre, img, sombra, extent, derecha = next((v for v in vistas if v[0] in ("Posterior", "Vista 2")), vistas[0])
        ancho = alto*(extent[1] - extent[0])/(extent[3] - extent[2])
        if ancho > ancho_max:
            alto, ancho = alto*ancho_max/ancho, ancho_max
        ax = fig.add_axes([x0/A4[0], 1 - (y0 + alto)/A4[1], ancho/A4[0], alto/A4[1]])
        _dibujar_mapa(ax, img, sombra, extent, vmax)
        loc = caso["localizacion"]
        if loc and loc.get("ancla") and nombre == "Posterior":
            a = np.asarray(loc["ancla"])
            ax.axvline(float(a @ derecha), color="white", lw=0.6, ls=(0, (4, 3)), alpha=0.9)
            ax.axhline(a[2], color="white", lw=0.6, ls=(0, (4, 3)), alpha=0.9)
            ax.text(extent[0], a[2] - 8, " hombros", fontsize=6.5, color="white", ha="left", va="top")
        punto = caso["res"].get("psd_point_patient_mm")
        if punto:
            ax.plot(np.dot(punto, derecha), punto[2], "o", ms=5.5, mfc="none", mec=TINTA, mew=1.2)
            ax.plot(np.dot(punto, derecha), punto[2], "o", ms=1.6, color=TINTA)
        if nombre == "Posterior":
            ax.text(0, -0.01, "Izquierda", transform=ax.transAxes, fontsize=7.5, color=GRIS, va="top")
            ax.text(1, -0.01, "Derecha", transform=ax.transAxes, fontsize=7.5, color=GRIS, va="top", ha="right")
    else:
        ancho = min(ancho_max, alto*1.4)
        ax = fig.add_axes([x0/A4[0], 1 - (y0 + alto)/A4[1], ancho/A4[0], alto/A4[1]])
        _mapa_plano(ax, caso, vmax)
    _barra(fig, [(x0 + ancho + 0.12)/A4[0], 1 - (y0 + alto*0.9)/A4[1], 0.1/A4[0], alto*0.8/A4[1]], vmax)
    return alto


def _hoja_resumen(pdf, caso, vistas, informe_id, centro, datos):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "Hoja resumen", 1, informe_id, centro)
    h.seccion("1. Identificación del procedimiento")
    h.campos(_identificacion(caso, datos))
    h.seccion("2. Información del equipo")
    h.campos(_equipo(caso))
    h.seccion("3. Indicadores dosimétricos registrados")
    filas, colores, negritas = _indicadores(caso)
    cols = [(MARGEN, "left"), (MARGEN + 3.55, "right"), (MARGEN + 3.75, "left"), (A4[0] - MARGEN, "right")]
    h.tabla(filas, cols, cabecera=["Magnitud", "Total", "Escopia / adquisición", "Nivel de seguimiento*"],
            colores=colores, negritas=negritas)
    h.parrafo("* Niveles del OIEA (2022) para el seguimiento del paciente cuando no se dispone de la dosis pico en "
              "piel. Valores tomados del RDSR del equipo, sin corregir.", size=7.5, color=GRIS)
    h.seccion("4. Estimación dosimétrica")
    y0 = h.y
    ancho_tabla = 3.55
    for etiqueta, valor in _estimacion(caso):
        if etiqueta:
            h.texto(MARGEN, etiqueta, size=8.5, color=GRIS, y=h.y)
            negrita = etiqueta.startswith("Dosis pico")
            h.texto(MARGEN + 1.75, valor, size=10 if negrita else 9, peso="bold" if negrita else "normal", y=h.y)
            h.y += 0.2
        else:
            h.y -= 0.05
            h.parrafo(valor, size=7.5, color=GRIS, x=MARGEN + 1.75, ancho=ancho_tabla - 1.75, interlinea=1.3)
            h.y += 0.07
    fin_tabla = h.y
    alto = _mapa_posterior(fig, h, caso, vistas, MARGEN + ancho_tabla + 0.45, y0, 2.2, ANCHO - ancho_tabla - 1.15)
    h.y = y0 + alto + 0.15
    h.parrafo("Figura 1. Dosis en piel vista desde detrás del paciente, con la misma escala de color que el visor. "
              "Círculo: dosis pico; trazos blancos: línea media y línea de los hombros; contorno negro y rayado: "
              "2 Gy o más; discontinuo: 3 Gy.", size=7.5, color=GRIS, x=MARGEN + ancho_tabla + 0.2,
              ancho=ANCHO - ancho_tabla - 0.2, interlinea=1.3)
    h.y = max(h.y, fin_tabla) - 0.02
    # Valoración
    frase, accion, alerta = _valoracion(caso)
    nivel = 2 if caso["psd"] >= NIVELES["psd_gy"] else 1 if alerta else 0
    fondo = ("#eef6f0", "#fff6df", "#fbe9e7")[nivel]
    borde = ("#7fb894", "#e0b44a", "#c9413a")[nivel]
    y_caja = h.y + 0.04
    h.y = y_caja + 0.08
    h.texto(MARGEN + 0.12, "VALORACIÓN", size=7.5, peso="bold", color=GRIS, alto=0.16)
    h.parrafo(frase, size=9.5, peso="bold", x=MARGEN + 0.12, ancho=ANCHO - 0.24)
    h.parrafo(accion, size=9.5, x=MARGEN + 0.12, ancho=ANCHO - 0.24)
    h.rect(MARGEN, y_caja, ANCHO, h.y - y_caja + 0.04, borde=borde, fondo=fondo, grosor=0.8).set_zorder(-1)
    _pie(fig, caso, 1)
    pdf.savefig(fig); plt.close(fig)


def _superficie(caso):
    eleccion = caso["seleccion"].get("mesh_choice")
    if caso["plano"]:
        return "una superficie plana de referencia"
    if eleccion == "patient_stl":
        return "la superficie corporal obtenida del TC del propio paciente"
    return "un modelo antropomórfico de superficie"


def _conclusion(caso):
    ev = caso["eventos"]
    n_esc = sum(e["escopia"] for e in ev)
    origen = (f"el RDSR del equipo ({len(ev)} eventos: {n_esc} de escopia y {len(ev) - n_esc} series de adquisición)"
              if ev else "los eventos de irradiación registrados")
    partes = [f"Estimación realizada a partir de {origen} sobre {_superficie(caso)}."]
    loc = caso["localizacion"]
    donde = f" y se localiza en {loc['texto'][0].lower() + loc['texto'][1:]}" if loc else ""
    partes.append(f"La dosis pico en piel es de {_num(caso['psd'])} Gy{donde}.")
    psd = caso["psd"]
    if psd >= NIVELES["psd_gy"]:
        partes.append(f"Unos {_num(caso['areas'][3.0], 0)} cm² de piel reciben 3 Gy o más. Al superarse el nivel de "
                      "seguimiento, se recomienda informar al paciente, dejar constancia de la dosis en su historia "
                      "clínica y revisar la piel de la zona durante el mes siguiente.")
    elif psd >= UMBRAL_PIEL_GY:
        partes.append(f"Unos {_num(caso['areas'][2.0], 0)} cm² de piel superan el umbral de eritema transitorio "
                      "(2 Gy) sin alcanzar el nivel de seguimiento de 3 Gy. Conviene dejar constancia de la dosis en "
                      "la historia clínica e indicar al paciente que consulte si nota enrojecimiento en la zona.")
    else:
        partes.append("Ningún punto de la piel alcanza el umbral de 2 Gy: no se esperan reacciones tisulares y no "
                      "procede seguimiento clínico por este motivo.")
    partes.append("Si el paciente se ha sometido a otros procedimientos guiados por fluoroscopia sobre la misma zona "
                  "en los últimos meses, las dosis deben valorarse conjuntamente.")
    return " ".join(partes)


def _hoja_informe(pdf, caso, vistas, informe_id, centro):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "Informe dosimétrico", 2, informe_id, centro)
    vmax = max(caso["psd"], 1e-6)
    # 1. Distribución espacial
    h.seccion("1. Distribución espacial de la dosis en la piel")
    alto = 1.7
    if vistas:
        anchos = [(v[3][1] - v[3][0])/(v[3][3] - v[3][2])*alto for v in vistas]
        total = sum(anchos) + 0.15*(len(anchos) - 1)
        escala = min(1.0, (ANCHO - 0.75)/total)
        x = MARGEN + max(0.0, (ANCHO - 0.75 - total*escala)/2)
        for (nombre, img, sombra, extent, derecha), w in zip(vistas, anchos):
            ax = fig.add_axes([x/A4[0], 1 - (h.y + alto*escala + 0.18)/A4[1], w*escala/A4[0], alto*escala/A4[1]])
            _dibujar_mapa(ax, img, sombra, extent, vmax, titulo=nombre)
            punto = caso["res"].get("psd_point_patient_mm")
            if punto:
                ax.plot(np.dot(punto, derecha), punto[2], "o", ms=4.5, mfc="none", mec=TINTA, mew=1.0)
            x += w*escala + 0.15
        _barra(fig, [(x + 0.02)/A4[0], 1 - (h.y + alto*escala + 0.1)/A4[1], 0.1/A4[0], alto*escala*0.8/A4[1]], vmax)
        h.y += alto*escala + 0.3
    else:
        ax = fig.add_axes([(MARGEN + 0.5)/A4[0], 1 - (h.y + alto)/A4[1], 4.5/A4[0], alto/A4[1]])
        _mapa_plano(ax, caso, vmax)
        _barra(fig, [(MARGEN + 5.2)/A4[0], 1 - (h.y + alto*0.9)/A4[1], 0.1/A4[0], alto*0.8/A4[1]], vmax)
        h.y += alto + 0.12
    h.parrafo("Figura 2. Vista posterior y oblicuas posteriores a 45° de la superficie del paciente, con la escala de "
              "color y las isodosis de la figura 1. Círculo: punto de dosis pico.", size=7.5, color=GRIS)
    # 2. Histograma y evolución
    h.seccion("2. Superficie irradiada y evolución del kerma")
    alto_g = 1.3
    y_g = h.y + 0.12
    ax1 = fig.add_axes([(MARGEN + 0.45)/A4[0], 1 - (y_g + alto_g + 0.25)/A4[1], 2.6/A4[0], (alto_g + 0.25)/A4[1]])
    _figura_hda(ax1, caso)
    ax2 = fig.add_axes([(MARGEN + 3.65)/A4[0], 1 - (y_g + alto_g)/A4[1], 2.75/A4[0], alto_g/A4[1]])
    tira = fig.add_axes([(MARGEN + 3.65)/A4[0], 1 - (y_g + alto_g + 0.25)/A4[1], 2.75/A4[0], 0.2/A4[1]])
    _figura_kerma(ax2, tira, caso)
    h.y = y_g + alto_g + 0.62
    h.parrafo("Figura 3. Izquierda: área de piel que recibe al menos cada dosis, coloreada con la escala del mapa. "
              "Derecha: kerma acumulado en el punto de referencia a lo largo del procedimiento; debajo, cada evento "
              "de escopia (gris) y cada serie de adquisición (naranja) con su duración.", size=7.5, color=GRIS)
    # 3. Métricas
    h.seccion("3. Métricas de superficie")
    sm = caso["res"].get("surface_metrics", {}).get("irradiated_surface", {})
    ar = caso["areas"]
    cols = [(MARGEN, "left"), (MARGEN + 2.9, "right"), (MARGEN + 3.45, "left"), (A4[0] - MARGEN, "right")]
    h.tabla([["Área irradiada", f"{_num(caso['area_irradiada'], 0)} cm²", "Piel con 1 Gy o más", f"{_num(ar[1.0], 0)} cm²"],
             ["Dosis media en el área irradiada", _num(sm.get("dmean_gy"), 2, "Gy"), "Piel con 2 Gy o más",
              f"{_num(ar[2.0], 0)} cm²"],
             ["Dosis en el 2 % más expuesto (D2 %)", _num(sm.get("d2_percent_gy"), 2, "Gy"),
              "Piel con 3 Gy o más", f"{_num(ar[3.0], 0)} cm²"]],
            cols, negritas={(1, 3)} if ar[2.0] > 0 else None)
    # 4. Conclusión
    h.seccion("4. Conclusión")
    h.parrafo(_conclusion(caso), size=9.5, interlinea=1.45)
    # Firma
    y_f = h.y + 0.1
    h.texto(MARGEN, f"Fecha: {_fecha_larga(date.today())}", size=9, y=y_f)
    for x, rol in ((MARGEN, "Especialista en Radiofísica Hospitalaria"),
                   (A4[0]/2 + 0.2, "Visto bueno: médico responsable del procedimiento")):
        h.texto(x, "Fdo.:", size=9, y=y_f + 0.36)
        fig.add_artist(_linea(fig, x + 0.4, x + 3.1, y_f + 0.49, 0.5, TINTA, ":"))
        h.texto(x + 0.4, rol, size=8, color=GRIS, y=y_f + 0.53)
    h.y = A4[1] - 0.9
    h.parrafo("Referencias: ICRP Publicación 85 (2000); Miller et al., J Vasc Interv Radiol 2012;23:11-18; OIEA, "
              "niveles de seguimiento de pacientes (2022); NCRP Report 168 (2010); AAPM MPPG 12.a (2022); Balter et "
              "al., Radiology 2010;254:326-341; Real Decreto 601/2019, art. 15.2.", size=6.5, color=GRIS,
              interlinea=1.3)
    _pie(fig, caso, 2)
    pdf.savefig(fig); plt.close(fig)


def generar_informe(resultados, *, rdsr=None, salida=None, equipo: dict | None = None,
                    centro: str | None = None, datos: dict | None = None) -> Path:
    """Escribe ``informe_dosimetrico.pdf`` (o ``salida``) en la carpeta de resultados.

    ``datos`` admite ``procedimiento``, ``servicio`` y ``medico`` para completar lo que el RDSR no trae.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    resultados = Path(resultados)
    caso = cargar_caso(resultados, Path(rdsr) if rdsr else None, equipo)
    return _escribir(caso, resultados, salida, centro, datos or {})


def _escribir(caso, resultados, salida, centro, datos):
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    if centro is None:
        dispositivo = (caso["equipo"].get("_profile") or {}).get("device") or {}
        centro = _valor(dispositivo.get("institution")) or caso["rdsr"].get("institucion") or None
    vistas = _vistas(caso)
    fecha = min((e["t"] for e in caso["eventos"] if e["t"]), default=None)
    sello = (caso["audit"].get("rdsr_sha256") or "000000")[:6].upper()
    informe_id = f"DD-{fecha:%Y%m%d}-{sello}" if fecha else f"DD-{sello}"
    salida = Path(salida) if salida else Path(resultados)/"informe_dosimetrico.pdf"
    estilo = {"font.family": "serif", "font.serif": FUENTES, "mathtext.fontset": "stix", "pdf.fonttype": 42,
              "axes.unicode_minus": False}
    with plt.rc_context(estilo), PdfPages(salida) as pdf:
        _hoja_resumen(pdf, caso, vistas, informe_id, centro, datos)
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
    p.add_argument("--centro", help="Primera línea de la cabecera (centro y servicio)")
    p.add_argument("--procedimiento", help="Tipo de procedimiento, si el RDSR no lo trae")
    p.add_argument("--servicio", help="Servicio clínico, si el perfil no lo trae")
    p.add_argument("--medico", help="Profesional responsable, si el RDSR no lo trae")
    a = p.parse_args(argv)
    datos = {k: v for k, v in (("procedimiento", a.procedimiento), ("servicio", a.servicio), ("medico", a.medico)) if v}
    ruta = generar_informe(a.resultados, rdsr=a.rdsr, salida=a.salida, centro=a.centro, datos=datos)
    print(f"Informe: {ruta}")
    return 0
