"""Informe dosimétrico en PDF de un caso: hoja resumen e informe dosimétrico (dos hojas A4).

Se genera a partir de lo que deja el cálculo en la carpeta de resultados
(``auditoria/resultados.json.gz``, ``mapa_dosis.npz`` y ``auditoria/configuracion_efectiva.json``) y del RDSR
del procedimiento, del que se leen los indicadores registrados por el equipo, la
región anatómica, la intención, el médico que lo realizó y la hora, el tipo y los
pulsos de cada evento. Solo depende de matplotlib y, para el RDSR, de pydicom.

    python -m dermadose.informe CARPETA_RESULTADOS [--rdsr RDSR.dcm] [--salida informe.pdf]
                                [--procedimiento TEXTO] [--medico TEXTO] [--paciente TEXTO]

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
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

# Niveles de seguimiento tras el procedimiento (OIEA, 2022; NCRP 168, 2010). La dosis pico
# en piel es el indicador principal; los demás solo orientan si no se dispone de ella.
NIVELES = {"psd_gy": 3.0, "ka_r_gy": 5.0, "kap_gy_cm2": 500.0, "escopia_min": 60.0}
UMBRAL_PIEL_GY = 2.0          # eritema transitorio (Balter et al., Radiology 2010)
ISODOSIS_1GY = 1.0
# Isodosis que se dibujan en los mapas (solo las que se alcanzan): nivel, estilo de línea y nombre.
ISODOSIS = ((ISODOSIS_1GY, (0, (1.2, 1.4)), "punteada"),
            (UMBRAL_PIEL_GY, "solid", "continua"),
            (NIVELES["psd_gy"], (0, (3.5, 1.8)), "discontinua"))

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
# Cabecera y pie fijos: el informe lo emite el servicio de física, no la sala.
SERVICIO = "Servicio de Radiofísica y Protección Radiológica"
PIE = "Informe dosimétrico del procedimiento intervencionista"
AZUL = "#1f4e79"
LOGOS = Path(__file__).resolve().parents[1]/"data"/"logos"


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
    planos_vistos: dict = {}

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
                    if clave and numero(sub2) is not None:
                        # Equipos biplano: un acumulado por plano. Dosis, PKA e imágenes se suman;
                        # los tiempos, no (los dos planos pueden emitir a la vez): se toma el mayor.
                        if clave in planos_vistos.get(id(item), set()):
                            continue
                        planos_vistos.setdefault(id(item), set()).add(clave)
                        if clave not in out:
                            out[clave] = numero(sub2)
                        elif clave.endswith("_s"):
                            out[clave] = max(out[clave], numero(sub2))
                        else:
                            out[clave] += numero(sub2)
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
    for campo, clave in (("PatientID", "paciente"), ("PatientSex", "sexo"), ("PatientAge", "edad"), ("PatientWeight", "peso"),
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
    from dermadose.salida.archivos import cargar_mapa, leer_json_auditoria, leer_resultados
    res = leer_resultados(resultados)
    mapa = cargar_mapa(resultados)
    seleccion = leer_json_auditoria(resultados, "seleccion_entrada.json")
    if rdsr is None:
        ruta = seleccion.get("rdsr")
        rdsr = Path(ruta) if ruta and Path(ruta).is_file() else None
    if rdsr is None and len(dcm := sorted(resultados.glob("*.dcm"))) == 1:
        rdsr = dcm[0]                                       # demo: el RDSR sintético queda junto a los resultados
    if equipo is None:
        equipo = leer_json_auditoria(resultados, "configuracion_efectiva.json") or None
    audit = res.get("audit", {})
    dosis = np.asarray(mapa["dose_gy"], dtype=float)
    area = np.asarray(mapa["area_mm2"], dtype=float)
    plano = dosis.ndim == 2 or mapa["faces"].size == 0          # superficie en rejilla (plano, cilindro)
    datos = _leer_rdsr(rdsr)
    caso = {"res": res, "mapa": mapa, "dosis": dosis, "area_mm2": area, "plano": plano,
            "rdsr": datos, "eventos": datos["eventos"], "equipo": equipo or {}, "audit": audit,
            "seleccion": seleccion}
    caso["psd"] = float(res.get("psd_point_gy", np.max(dosis)))
    try:   # intervalo del 95 % de la PSD real según lo que el perfil declara medido o supuesto
        from dermadose.calculo.incertidumbre import budget, surface_kind
        caso["incertidumbre"] = budget(equipo or {}, surface_kind(seleccion), caso["psd"]) if equipo else None
    except Exception:  # noqa: BLE001 - el informe nunca se detiene por esto
        caso["incertidumbre"] = None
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
    hombros = ancla is not None and res.get("registration_anchor_definition") in ("posterior_shoulder_midline", "shoulder_top_lateral_centre_posterior_back")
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
def _muestras(m, px):
    """Puntos que cubren cada cara (el centroide en mallas finas, varios por cara en mallas gruesas)."""
    P, A = np.asarray(m["patient_points_mm"], float), np.asarray(m["area_mm2"], float)
    n = np.clip(np.ceil(2*A/px**2), 1, 600).astype(int)
    if n.sum() > 3_000_000:                                   # límite de memoria en mallas enormes y gruesas
        n = np.maximum(1, (n*3_000_000/n.sum()).astype(int))
    if n.max() == 1 or "vertices_mm" not in m or m["faces"].size == 0:
        return P, np.arange(len(P))
    V, F = np.asarray(m["vertices_mm"], float), np.asarray(m["faces"], int)
    cara = np.repeat(np.arange(len(F)), n)
    r = np.random.default_rng(0).random((len(cara), 2))
    fuera = r.sum(1) > 1
    r[fuera] = 1 - r[fuera]
    a, b, c = V[F[cara, 0]], V[F[cara, 1]], V[F[cara, 2]]
    pts = a + r[:, :1]*(b - a) + r[:, 1:]*(c - a)
    unicos = n == 1
    pts[unicos[cara]] = P[cara[unicos[cara]]]
    return pts, cara


def _vista(caso: dict, direccion, px=2.0):
    """Raster de la vista de la malla desde `direccion` (del paciente al observador)."""
    m = caso["mapa"]
    D = caso["dosis"].ravel()
    N = np.asarray(m["normals"], float)
    P, cara = _muestras(m, px)
    v = np.asarray(direccion, float); v /= np.linalg.norm(v)
    derecha = np.cross(-v, [0, 0, 1.0]); derecha /= np.linalg.norm(derecha)
    h, prof, z = P @ derecha, P @ v, P[:, 2]
    nd = (N @ v)[cara]
    # Encuadre: en un cuerpo entero (maniquí) se recorta en altura alrededor de la piel irradiada.
    zmin, zmax = z.min(), z.max()
    irradiada = D[cara] > 0.02*max(D.max(), 1e-12)
    if irradiada.any() and zmax - zmin > 900:
        zi0, zi1 = z[irradiada].min(), z[irradiada].max()
        alto = max(zi1 - zi0 + 300, 600)
        centro = (zi0 + zi1)/2
        zmin, zmax = max(zmin, centro - alto/2), min(zmax, centro + alto/2)
        dentro = (z >= zmin) & (z <= zmax)
        P, cara, h, prof, z, nd = P[dentro], cara[dentro], h[dentro], prof[dentro], z[dentro], nd[dentro]
    h0, z0 = h.min() - 6, zmin - 6
    W, H = int(np.ceil((h.max() + 6 - h0)/px)), int(np.ceil((zmax + 6 - z0)/px))
    lin = ((z - z0)/px).astype(int)*W + ((h - h0)/px).astype(int)
    from scipy import ndimage
    silueta = np.zeros(H*W, bool); silueta[lin] = True
    silueta = ndimage.binary_fill_holes(ndimage.binary_closing(silueta.reshape(H, W), iterations=2))
    idx = np.where(nd > 0.02)[0]
    orden = idx[np.lexsort((prof[idx], lin[idx]))]
    ultimo = np.r_[lin[orden][1:] != lin[orden][:-1], True]
    sel = orden[ultimo]
    dimg = np.full(H*W, np.nan); simg = np.full(H*W, np.nan)
    dimg[lin[sel]] = D[cara[sel]]; simg[lin[sel]] = nd[sel]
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
    # Isodosis de 1, 2 y 3 Gy: líneas nítidas con halo blanco, sobre un mapa suavizado ~3 mm para que no se dentren.
    from matplotlib import patheffects
    suave = ndimage.gaussian_filter(np.nan_to_num(img), 1.5)
    X = extent[0] + (np.arange(img.shape[1]) + .5)*(extent[1] - extent[0])/img.shape[1]
    Z = extent[2] + (np.arange(img.shape[0]) + .5)*(extent[3] - extent[2])/img.shape[0]
    halo = [patheffects.Stroke(linewidth=2.6, foreground="white"), patheffects.Normal()]
    for nivel, estilo, _ in ISODOSIS:
        if suave.max() >= nivel:
            cs = ax.contour(X, Z, suave, levels=[nivel], colors=TINTA, linewidths=1.1, linestyles=[estilo], zorder=4)
            cs.set(path_effects=halo)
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
    for nivel, estilo, _ in ISODOSIS:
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
    vmax = d.max() if d.max() > 0 else 1.0
    u = np.linspace(0, vmax, 300)
    orden = np.argsort(d)
    acumulada = np.cumsum(a[orden][::-1])[::-1]/100           # área con dosis ≥ d[orden[i]]
    area = np.interp(u, d[orden], acumulada, left=acumulada[0], right=0)
    area = np.where(u <= d.max(), np.maximum(area, a[orden][-1]/100), 0)
    ok = area >= 1
    ax.set_yscale("log"); ax.set_ylim(1, max(area.max()*2.5, 10)); ax.set_xlim(0, vmax*1.04)
    ax.fill_between(u[ok], 1, area[ok], color="#d5dade", lw=0)
    ax.plot(u[ok], area[ok], color=TINTA, lw=0.9)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, p: f"{v:g}".replace(".", ",")))
    for nivel, estilo, _ in ISODOSIS[:2]:
        if vmax >= nivel:
            ax.axvline(nivel, color=TINTA, lw=0.8, ls=estilo)
            ax.text(nivel, 1.15, f" {nivel:g} Gy", fontsize=7.5, color=TINTA, va="bottom")
    irr = caso["area_irradiada"]
    ax.text(0.97, 0.95, f"Área irradiada: {_num(irr, 0)} cm²\nÁrea ≥ 1 Gy: {_num(caso['areas'][1.0], 0)} cm²\n"
            f"Área ≥ 2 Gy: {_num(caso['areas'][2.0], 0)} cm²",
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

    def campos(self, filas, alto=0.37):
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
                self.texto(x + 0.06, valor, size=size, y=self.y + 0.16)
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


def _linea_v(fig, x, y0, y1, grosor, color):
    from matplotlib.lines import Line2D
    return Line2D([x/A4[0], x/A4[0]], [1 - y0/A4[1], 1 - y1/A4[1]], transform=fig.transFigure, lw=grosor,
                  color=color, solid_capstyle="butt")


def _fecha_corta(iso):
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(iso)


def _logo(fig, nombre, x, y, alto, ha="left"):
    """Logo de data/logos con su borde superior en y (pulgadas desde arriba); devuelve su ancho."""
    ruta = LOGOS/nombre
    if not ruta.is_file():
        return 0.0
    import matplotlib.image as mpimg
    img = mpimg.imread(ruta)
    ancho = alto*img.shape[1]/img.shape[0]
    x0 = x - ancho if ha == "right" else x
    ax = fig.add_axes([x0/A4[0], 1 - (y + alto)/A4[1], ancho/A4[0], alto/A4[1]])
    ax.imshow(img, interpolation="lanczos")
    ax.set_axis_off()
    return ancho


def _cabecera(h, caso, subtitulo, pagina, informe_id, centro=None, n_paginas=3):
    """Logos del SCS y de Valdecilla, el servicio de física y el título. ``centro`` ya no se usa."""
    arriba = MARGEN - 0.38
    _logo(h.fig, "scs.png", MARGEN, arriba, 0.62)
    _logo(h.fig, "valdecilla.png", A4[0] - MARGEN, arriba + 0.02, 0.36, ha="right")
    h.texto(A4[0] - MARGEN, SERVICIO, size=8.5, color=GRIS, ha="right", y=arriba + 0.48)
    h.y = arriba + 0.74
    h.fig.add_artist(_linea(h.fig, MARGEN, A4[0] - MARGEN, h.y, 1.4, AZUL))
    h.y += 0.16
    if pagina == 1:
        h.texto(A4[0]/2, "INFORME DOSIMÉTRICO DE PROCEDIMIENTO INTERVENCIONISTA", size=12.5, peso="bold",
                ha="center", alto=0.24)
        h.texto(A4[0]/2, subtitulo.upper(), size=8.5, ha="center", alto=0.16)
    else:
        h.texto(A4[0]/2, subtitulo.upper(), size=11, peso="bold", ha="center", alto=0.24)


def _pie(fig, caso, pagina, n_paginas=3):
    n_paginas = caso.get("n_paginas", n_paginas)
    fig.add_artist(_linea(fig, MARGEN, A4[0] - MARGEN, A4[1] - 0.62, 0.4, GRIS_CLARO))
    texto = " · ".join(t for t in (PIE, caso.get("informe_id"), f"emitido el {date.today():%d/%m/%Y}") if t)
    fig.text(MARGEN/A4[0], 0.44/A4[1], texto, fontsize=7, color=GRIS, ha="left", va="bottom")
    fig.text(1 - MARGEN/A4[0], 0.44/A4[1], f"Página {pagina} de {n_paginas}", fontsize=7, color=GRIS, ha="right",
             va="bottom")


# Recomendaciones de la Sociedad Española de Radiología Médica y la Sociedad Española de Protección
# Radiológica: «Propuesta de textos a incluir en los consentimientos informados de pruebas radiológicas
# relativos a riesgos por radiaciones ionizantes», SERAM-SEPR, febrero de 2012. Niveles (tabla 1): dosis
# máxima acumulada en piel 3 Gy, Ka,r 5 Gy, PKA 500 Gy·cm², escopia 60 min; registrar la dosis de cada
# procedimiento y tener en cuenta los previos sobre la misma zona en los 6 meses anteriores; si se supera
# un nivel, evaluar la necesidad de seguimiento clínico, con revisión de la zona a las 2-3 semanas.
REFERENCIA_VALORACION = "SERAM-SEPR (2012) y SEFM-SEPR (2020)"
# SEFM-SEPR, «Requisitos básicos para los sistemas de registro y gestión de dosis en pacientes sometidos a
# exploraciones de diagnóstico por imagen», Rev Fis Med 2020;21(1):41-53: indicadores a registrar en
# intervencionismo (PKA, Ka,r, tiempo de fluoroscopia, adquisiciones de cine); alarmas con umbrales de aviso
# configurables, sin valores fijados; si se superan, avisar al médico para incluir al paciente en un
# protocolo de seguimiento; la información de la exposición forma parte del informe del procedimiento.


def _valoracion(caso) -> tuple[str, str, bool]:
    """Frase con la PSD, recomendación (SERAM-SEPR, 2012) y si conviene avisar (PSD ≥ 2 Gy)."""
    psd = caso["psd"]
    base = f"Peak Skin Dose (PSD) estimada: {_num(psd)} Gy."
    previos = (" Deben tenerse en cuenta los procedimientos realizados sobre la misma zona en los 6 meses "
               "anteriores.")
    if psd >= NIVELES["psd_gy"]:
        return (base, "Supera el nivel de 3 Gy de dosis máxima acumulada en piel. Se recomienda dejar constancia de "
                "la dosis en la historia clínica, informar al paciente y comunicarlo al médico responsable para "
                "valorar su inclusión en un protocolo de seguimiento; si se indica, la zona irradiada se revisará "
                "en un plazo aproximado de 2 a 3 semanas."
                + previos, True)
    if psd >= UMBRAL_PIEL_GY:
        return (base, "Supera el umbral de eritema transitorio (2 Gy) sin alcanzar el nivel de 3 Gy a partir del cual "
                "se recomienda evaluar el seguimiento clínico." + previos, True)
    return (base, "Por debajo de 2 Gy en toda la piel: no se esperan reacciones tisulares.", False)


def _texto_omitidos(caso) -> str:
    """Eventos del RDSR que no entraron en el cálculo por geometría inválida con kerma despreciable."""
    omitidos = caso["res"].get("omitted_events") or []
    if not omitidos:
        return ""
    total = len(caso["res"].get("events") or []) + len(omitidos)
    nombres = {"sid_mm": "SID", "sod_mm": "distancia foco–isocentro", "srp_mm": "distancia foco–punto de referencia"}
    partes = []
    for o in omitidos:
        if o.get("ka_r_gy") is None:
            partes.append(f"evento {o['event_index']} de {total} (sin kerma de referencia ni KAP: su dosis no se incluye)")
            continue
        malas = ", ".join(nombres.get(d.split("=")[0], d.split("=")[0]) + (" ausente" if d.endswith("None") else
                          " = " + d.split("=")[1].replace(".", ",") + " mm") for d in o["invalid_distances"])
        fraccion = o.get("fraction_of_total_ka_r")
        partes.append(f"evento {o['event_index']} de {total} ({malas}; Ka,r {_num(o['ka_r_gy'] * 1000, 4)} mGy"
                      + (f", {_num(fraccion * 100, 3)} % del total" if fraccion is not None else "") + ")")
    plural = len(omitidos) > 1
    despreciables = any(o.get("ka_r_gy") is not None for o in omitidos)
    return ("Se omitieron: " if plural else "Se omitió el ") + "; ".join(partes) + (
        ". Los de geometría inválida tienen kerma despreciable: su contribución a la dosis en piel no supera ese kerma."
        if despreciables else ".")


def _texto_completados(caso) -> str:
    """Datos del RDSR completados (eventos próximos, perfil o relaciones físicas)."""
    return " ".join(a for a in caso["res"].get("assumptions", [])
                    if a.startswith("Datos ausentes o imposibles") or a.startswith("SID nula o ausente"))


def _texto(v):
    return v if v not in (None, "") else NO_CONSTA


def _numero_es(valor):
    """Peso en texto con coma decimal y sin ceros sobrantes; None si no es un número."""
    if valor in (None, ""):
        return None
    try:
        x = float(str(valor).replace(",", "."))
    except ValueError:
        return None
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _identificacion(caso, datos):
    r, ev = caso["rdsr"], caso["eventos"]
    tiempos = sorted(e["t"] for e in ev if e["t"])
    fecha = f"{tiempos[0]:%d/%m/%Y}" if tiempos else NO_CONSTA
    horas = f"{tiempos[0]:%H:%M}" if tiempos else NO_CONSTA
    fines = [e["t"] + timedelta(seconds=e["duracion_s"] or 0) for e in ev if e["t"]]
    hora_fin = f"{max(fines):%H:%M}" if fines else NO_CONSTA
    from dermadose.entrada.paciente import sexo as _sexo
    bruto = datos.get("sexo") or r.get("sexo")
    sexo = {"M": "Varón", "F": "Mujer"}.get(_sexo(bruto), bruto)
    edad = datos.get("edad") or r.get("edad")
    edad = None if edad in (None, "") else str(edad).strip()
    if edad and edad.replace(",", ".").replace(".", "", 1).isdigit():
        edad = f"{edad} años"
    if edad and edad[-1] in "YMWD" and edad[:-1].isdigit():
        edad = f"{int(edad[:-1])} " + {"Y": "años", "M": "meses", "W": "semanas", "D": "días"}.get(edad[-1], "")
    regiones = datos.get("region") or ", ".join(REGIONES.get(x.lower(), x) for x in r.get("regiones", [])) or None
    intencion = INTENCIONES.get((r.get("intencion") or "").lower(), r.get("intencion"))
    procedimiento = datos.get("procedimiento") or r.get("estudio")
    if not procedimiento:
        partes = [intencion and f"{intencion}", r.get("protocolos") and "protocolo " + r["protocolos"][0]]
        procedimiento = "; ".join(p for p in partes if p) or None
    perfil = (caso["equipo"].get("_profile") or {}).get("device") or {}
    medico = datos.get("medico") or ", ".join(r.get("medicos", [])) or r.get("medico_cabecera")
    peso = _numero_es(datos.get("peso") or r.get("peso"))
    return [[("Identificación del paciente", _texto(datos.get("paciente") or r.get("paciente")), 0.25), ("Sexo", _texto(sexo), 0.1),
             ("Edad", _texto(edad), 0.11), ("Peso", _texto(peso and f"{peso} kg"), 0.11), ("Fecha", fecha, 0.13),
             ("Hora de inicio", horas, 0.15), ("Hora de fin", hora_fin, 0.15)],
            [("Tipo de procedimiento", _texto(procedimiento), 0.66), ("Región anatómica", _texto(regiones), 0.34)],
            [("Profesional responsable", _texto(medico), 1.0)]]


def _equipo(caso, datos=None):
    datos = datos or {}
    r, eq = caso["rdsr"], caso["equipo"]
    perfil = (eq.get("_profile") or {}).get("device") or {}
    fabricante = _valor(perfil.get("manufacturer")) or eq.get("manufacturer") or r.get("fabricante")
    modelo = _valor(perfil.get("model")) or eq.get("model") or r.get("modelo")
    sala = datos.get("sala") or r.get("estacion") or _valor(perfil.get("name"))
    return [[("Fabricante y modelo", _texto(" ".join(x for x in (fabricante, modelo) if x)), 0.5),
             ("Sala", _texto(sala), 0.5)]]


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
    loc = caso["localizacion"]
    sm = caso["res"].get("surface_metrics", {}).get("irradiated_surface", {})
    filas = []
    acu = caso.get("acumulado")
    if acu:
        previos = acu["n_procedimientos"] - 1
        total = (f"Dosis acumulada: PSD {_num(acu['psd_acumulada_gy'])} Gy" if acu["mapas_sumados_cara_a_cara"]
                 else f"Suma de las PSD: {_num(acu['suma_psd_gy'])} Gy (cota superior)")
        filas += [("Procedimientos previos", f"{previos} (desde {_fecha_corta(acu['desde'])})"),
                  ("", f"{total} en {acu['n_procedimientos']} procedimientos. Véase la hoja 3.")]
    filas += [("PSD promediada en 1 cm²", _num(caso["psd_1cm2"], 2, "Gy") if caso["psd_1cm2"] is not None else NO_CONSTA),
             ("Localización de la PSD", loc["texto"] if loc else NO_CONSTA),
             ("", loc["detalle"] if loc else ""),
             ("Superficie irradiada", f"{_num(caso['area_irradiada'], 0)} cm²"),
             ("Dosis media en esa superficie", _num(sm.get("dmean_gy"), 2, "Gy")),
             ("Piel con 1 Gy o más", f"{_num(caso['areas'][1.0], 0)} cm²"),
             ("Piel con 2 Gy o más", f"{_num(caso['areas'][2.0], 0)} cm²"),
             ("Piel con 3 Gy o más", f"{_num(caso['areas'][3.0], 0)} cm²")]
    return filas


def _texto_isodosis(caso):
    """Leyenda de las isodosis, solo de las que se alcanzan."""
    partes = [f"{_num(nivel, 0)} Gy ({nombre})" for nivel, _, nombre in ISODOSIS if caso["psd"] >= nivel]
    if not partes:
        return ""
    lista = partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]
    return f" Isodosis de {lista}."


def _mapa_posterior(fig, h, caso, vistas, x0, y0, alto, ancho_max):
    """Vista posterior con la escala del visor, el punto de la PSD y las líneas de referencia."""
    vmax = caso["psd"] if caso["psd"] > 0 else 1.0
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
    _cabecera(h, caso, "I. Resumen del procedimiento", 1, informe_id, centro)
    h.seccion("1. Identificación del procedimiento")
    h.campos(_identificacion(caso, datos))
    h.seccion("2. Información del equipo")
    h.campos(_equipo(caso, datos))
    h.seccion("3. Indicadores dosimétricos registrados")
    filas, colores, negritas = _indicadores(caso)
    cols = [(MARGEN, "left"), (MARGEN + 3.55, "right"), (MARGEN + 3.75, "left"), (A4[0] - MARGEN, "right")]
    negritas = set(negritas) | {(i, 0) for i in range(len(filas))}
    h.tabla(filas, cols, cabecera=["Indicador", "Total", "Escopia / adquisición", "Nivel de seguimiento"],
            colores=colores, negritas=negritas, alto=0.2)
    h.seccion("4. Estimación dosimétrica")
    y0 = h.y
    ancho_tabla = 3.55
    # Peak Skin Dose: primera línea, con el valor en cuerpo mayor y una raya fina debajo.
    h.texto(MARGEN, "Peak Skin Dose (PSD)", size=10, peso="bold", y=h.y + 0.02)
    h.texto(MARGEN + 1.75, f"{_num(caso['psd'])} Gy", size=13, peso="bold", y=h.y - 0.01)
    h.y += 0.3
    h.fig.add_artist(_linea(h.fig, MARGEN, MARGEN + ancho_tabla, h.y - 0.05, 0.6, TINTA))
    h.y += 0.04
    for etiqueta, valor in _estimacion(caso):
        if etiqueta:
            h.texto(MARGEN, etiqueta, size=8.5, color=GRIS, y=h.y)
            h.texto(MARGEN + 1.75, valor, size=9, y=h.y)
            h.y += 0.2
        else:
            h.y -= 0.05
            h.parrafo(valor, size=7.5, color=GRIS, x=MARGEN + 1.75, ancho=ancho_tabla - 1.75, interlinea=1.3)
            h.y += 0.07
    fin_tabla = h.y
    alto = _mapa_posterior(fig, h, caso, vistas, MARGEN + ancho_tabla + 0.45, y0, 2.0, ANCHO - ancho_tabla - 1.15)
    h.y = y0 + alto + 0.15
    h.parrafo("Figura 1. Dosis acumulada en la piel. Círculo: Peak Skin Dose." + _texto_isodosis(caso), size=7.5, color=GRIS, x=MARGEN + ancho_tabla + 0.2,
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
    if caso["psd"] >= UMBRAL_PIEL_GY:
        h.texto(MARGEN + 0.12, f"Recomendaciones según {REFERENCIA_VALORACION}.", size=7.5, color=GRIS,
                estilo="italic")
    h.rect(MARGEN, y_caja, ANCHO, h.y - y_caja + 0.04, borde=borde, fondo=fondo, grosor=0.8).set_zorder(-1)
    _pie(fig, caso, 1)
    pdf.savefig(fig); plt.close(fig)


# Balter et al., Radiology 2010;254:326-341 (tabla 3): reacciones esperables en un paciente medio
# tras una irradiación única, por intervalo de dosis pico en piel.
EFECTOS = [
    ("0–2", "—", "Sin efectos observables", "Sin efectos observables", "Sin efectos observables",
     "Sin efectos observables"),
    ("2–5", "1", "Eritema transitorio", "Depilación", "Recuperación del pelo", "Sin efectos esperables"),
    ("5–10", "1–2", "Eritema transitorio", "Eritema, depilación",
     "Recuperación; a dosis altas, eritema prolongado y depilación parcial permanente",
     "Recuperación; a dosis altas, atrofia o induración dérmica"),
    ("10–15", "2–3", "Eritema transitorio", "Eritema, depilación; posible descamación seca o húmeda",
     "Eritema prolongado; depilación permanente", "Telangiectasias, atrofia o induración; piel frágil"),
    ("> 15", "3–4", "Eritema transitorio; a dosis muy altas, edema y ulceración",
     "Eritema, depilación; descamación húmeda",
     "Atrofia dérmica, ulceración; probable intervención quirúrgica",
     "Telangiectasias, atrofia; posible necrosis tardía; probable cirugía"),
]
LIMITES_EFECTOS = (0, 2, 5, 10, 15)


def _tabla_efectos(h, psd):
    """Tabla de reacciones tisulares por intervalo de dosis, con la fila de la PSD del caso destacada."""
    anchos = [0.62, 0.48, 1.3, 1.45, 1.5, 1.42]
    cab = ["Dosis (Gy)", "Grado NCI", "Inmediato (< 2 sem.)", "Precoz (2–8 sem.)", "Medio plazo (6–52 sem.)",
           "Largo plazo (> 40 sem.)"]
    x = [MARGEN + sum(anchos[:i]) for i in range(len(anchos))]
    for xi, t in zip(x, cab):
        h.texto(xi + 0.04, t, size=7, color=GRIS, y=h.y)
    h.y += 0.17
    h.fig.add_artist(_linea(h.fig, MARGEN, A4[0] - MARGEN, h.y - 0.03, 0.6, TINTA))
    fila_psd = max(i for i, lim in enumerate(LIMITES_EFECTOS) if psd >= lim)
    for i, fila in enumerate(EFECTOS):
        lineas = [textwrap.wrap(t, int((w - 0.08)*72/(7.2*0.47))) or [""] for t, w in zip(fila, anchos)]
        alto = 0.12*max(len(l) for l in lineas) + 0.07
        if i == fila_psd:
            h.rect(MARGEN, h.y - 0.02, ANCHO, alto, borde="none", fondo="#e3e8ed").set_zorder(-1)
        for xi, ls in zip(x, lineas):
            for k, linea in enumerate(ls):
                h.texto(xi + 0.04, linea, size=7.2, y=h.y + 0.02 + 0.12*k, peso="bold" if i == fila_psd else "normal")
        h.y += alto
        h.fig.add_artist(_linea(h.fig, MARGEN, A4[0] - MARGEN, h.y - 0.02, 0.3, "#c4c4c4"))
    h.y += 0.04
    h.parrafo("Paciente medio, irradiación única. La respuesta varía "
              "entre pacientes y es mayor si la zona ya se había irradiado. Adaptada de Balter et al. (ref. 3).", size=7.2, color=GRIS, interlinea=1.3)



def _hoja_informe(pdf, caso, vistas, informe_id, centro):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "II. Informe dosimétrico", 2, informe_id, centro)
    vmax = caso["psd"] if caso["psd"] > 0 else 1.0
    # 1. Distribución espacial
    h.seccion("1. Distribución espacial de la dosis en la piel")
    alto = 2.3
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
    h.parrafo("Figura 2. Distribución de la dosis en la piel vista desde varios ángulos, con la escala de color de "
              "la figura 1. El círculo señala la Peak Skin Dose." + _texto_isodosis(caso), size=7.5, color=GRIS)
    # 2. Histograma y evolución
    h.seccion("2. Superficie irradiada y evolución del kerma")
    alto_g = 1.75
    y_g = h.y + 0.12
    ax1 = fig.add_axes([(MARGEN + 0.45)/A4[0], 1 - (y_g + alto_g + 0.25)/A4[1], 2.6/A4[0], (alto_g + 0.25)/A4[1]])
    _figura_hda(ax1, caso)
    ax2 = fig.add_axes([(MARGEN + 3.65)/A4[0], 1 - (y_g + alto_g)/A4[1], 2.75/A4[0], alto_g/A4[1]])
    tira = fig.add_axes([(MARGEN + 3.65)/A4[0], 1 - (y_g + alto_g + 0.25)/A4[1], 2.75/A4[0], 0.2/A4[1]])
    _figura_kerma(ax2, tira, caso)
    h.y = y_g + alto_g + 0.62
    h.parrafo("Figura 3. Izquierda: histograma dosis-área acumulado (área de piel que recibe al menos cada dosis). "
              "Derecha: kerma acumulado en el punto de referencia durante el procedimiento; debajo, los eventos de "
              "irradiación (escopia en gris, adquisición en naranja).", size=7.5, color=GRIS)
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
    # Datos del RDSR que faltaban o se omitieron: nota técnica, fuera de la valoración.
    from dermadose.entrada.default_factors import text as _texto_factores
    por_defecto = _texto_factores(caso["res"].get("default_factors") or [])
    if por_defecto:
        h.y += 0.1
        h.parrafo("Nota sobre los factores. " + por_defecto, size=7.5, color=GRIS, interlinea=1.3)
    notas = " ".join(t for t in (_texto_omitidos(caso), _texto_completados(caso)) if t)
    if notas:
        h.y += 0.1
        h.parrafo("Nota sobre los datos del RDSR. " + notas, size=7.5, color=GRIS, interlinea=1.3)
    _pie(fig, caso, 2)
    pdf.savefig(fig); plt.close(fig)


REFERENCIAS = [
    "SERAM, SEPR. Propuesta de textos para los consentimientos informados relativos a riesgos por radiaciones "
    "ionizantes. 2012.",
    "Miquelez Alonso S, et al. Requisitos básicos para los sistemas de registro y gestión de dosis (SEFM-SEPR). "
    "Rev Fis Med. 2020;21(1):41-53.",
    "Balter S, et al. Fluoroscopically guided interventional procedures: radiation effects on patients' skin and "
    "hair. Radiology. 2010;254(2):326-41.",
]


# Niveles de referencia para diagnóstico (NRD) nacionales en cardiología intervencionista de adultos:
# Sánchez RM, Fernández D, Vano E, Fernández JM. Updating national diagnostic reference levels for
# interventional cardiology and methodological aspects. Phys Med. 2020;70:169-175 (programa DOCCACI).
NRD_ESPANA = {
    "coronariografia": {"nombre": "Coronariografía", "kap_gy_cm2": 39.0, "ka_r_mgy": 530.0, "escopia_min": 6.7,
                        "imagenes": 760},
    "icp": {"nombre": "Intervencionismo coronario percutáneo (ICP)", "kap_gy_cm2": 78.0, "ka_r_mgy": 1300.0,
            "escopia_min": 15.0, "imagenes": 1300},
}
REFERENCIA_NRD = ("Sánchez RM, et al. Updating national diagnostic reference levels for interventional cardiology "
                  "and methodological aspects. Phys Med. 2020;70:169-75.")


def _tipo_nrd(texto: str | None) -> str | None:
    """Procedimiento con NRD español a partir del texto del tipo de procedimiento; None si no se reconoce."""
    import unicodedata
    if not texto:
        return None
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    palabras = set(t.replace(",", " ").replace(";", " ").replace("(", " ").replace(")", " ").split())
    if (palabras & {"icp", "pci", "ptca", "actp", "stent", "angioplastia"} or "intervencionismo coronario" in t
            or "intervencion coronaria" in t or "angioplastia" in t):
        return "icp"
    if "coronariograf" in t or "angiografia coronaria" in t or "cateterismo diagnostico" in t:
        return "coronariografia"
    return None


def _tabla_nrd(h, caso, clave):
    nrd = NRD_ESPANA[clave]
    r = caso["rdsr"]
    filas = [("Producto kerma-área (PKA)", caso["kap"], nrd["kap_gy_cm2"], 1, "Gy·cm²"),
             ("Kerma en el punto de referencia (Ka,r)", None if caso["ka_r"] is None else caso["ka_r"]*1000,
              nrd["ka_r_mgy"], 0, "mGy"),
             ("Tiempo de fluoroscopia", caso["escopia_min"], nrd["escopia_min"], 1, "min"),
             ("Imágenes adquiridas", caso["imagenes"], nrd["imagenes"], 0, "")]
    cols = [(MARGEN, "left"), (MARGEN + 3.6, "right"), (MARGEN + 4.9, "right"), (A4[0] - MARGEN, "right")]
    tabla, negritas = [], set()
    for i, (nombre, valor, ref, nd, unidad) in enumerate(filas):
        if valor is None:
            estado = "—"
        else:
            estado = "Superior al NRD" if valor > ref else "Inferior al NRD"
            if valor > ref:
                negritas |= {(i, 1), (i, 3)}
        tabla.append([nombre, _num(valor, nd, unidad) if valor is not None else NO_CONSTA,
                      _num(ref, nd, unidad) if nd else f"{_entero(ref)} {unidad}".strip(), estado])
    h.texto(MARGEN, "Procedimiento comparado: ", size=9, color=GRIS, y=h.y)
    h.texto(MARGEN + 1.55, nrd["nombre"], size=9, peso="bold")
    h.y += 0.04
    h.tabla(tabla, cols, cabecera=["Indicador", "Este procedimiento", "NRD", ""], negritas=negritas, alto=0.2)
    h.parrafo("Los NRD se refieren a la mediana de grupos de "
              "pacientes de talla estándar y no son límites de dosis: superarlos en un paciente concreto no indica "
              "una mala práctica, pero un exceso sistemático en la sala debe revisarse. NRD nacionales de "
              "cardiología intervencionista de adultos (ref. 4).", size=7.2, color=GRIS, interlinea=1.3)


def _hoja_efectos(pdf, caso, informe_id, centro, datos=None):
    import matplotlib.pyplot as plt
    datos = datos or {}
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    hoja = 4 if caso.get("acumulado") else 3   # con dosis acumulada, el anexo pasa a ser la última hoja
    _cabecera(h, caso, ("IV" if hoja == 4 else "III") + ". Anexo", hoja, informe_id, centro)
    h.seccion("Efectos tisulares según la dosis en piel")
    _tabla_efectos(h, caso["psd"])
    referencias = list(REFERENCIAS)
    clave = _tipo_nrd(datos.get("nrd")) or _tipo_nrd(datos.get("procedimiento") or caso["rdsr"].get("estudio"))
    if clave in NRD_ESPANA:
        h.seccion("Comparación con los niveles de referencia para diagnóstico (NRD) españoles")
        _tabla_nrd(h, caso, clave)
        referencias.append(REFERENCIA_NRD)
    # Referencias: bloque discreto al pie de la hoja.
    lineas = sum(len(textwrap.wrap(r, int((ANCHO - 0.2)*72/(7*0.47)))) for r in referencias)
    h.y = A4[1] - 0.75 - 0.18 - lineas*0.13
    h.fig.add_artist(_linea(h.fig, MARGEN, MARGEN + 1.6, h.y, 0.4, GRIS_CLARO))
    h.y += 0.06
    h.texto(MARGEN, "Referencias", size=7, peso="bold", color=GRIS, alto=0.14)
    for n, ref in enumerate(referencias, 1):
        h.texto(MARGEN, f"{n}.", size=7, color=GRIS, y=h.y)
        h.parrafo(ref, size=7, color=GRIS, x=MARGEN + 0.18, ancho=ANCHO - 0.2, interlinea=1.3)
    _pie(fig, caso, hoja)
    pdf.savefig(fig); plt.close(fig)


def _superficie(nombre) -> str:
    texto = str(nombre or "")
    if texto.upper().startswith("ICRP"):
        return "Maniquí ICRP " + texto[4:].replace("145_", "").replace("_", " ")
    return "TC del paciente" if texto else NO_CONSTA


def _hoja_acumulada(pdf, caso, informe_id, centro):
    """Hoja 4: procedimientos del paciente y dosis total, solo si tiene procedimientos previos en la base."""
    import matplotlib.pyplot as plt
    acu = caso["acumulado"]
    fig = plt.figure(figsize=A4)
    h = _Hoja(fig)
    _cabecera(h, caso, "III. Dosis acumulada del paciente", 3, informe_id, centro)
    h.seccion("Procedimientos del paciente registrados en DermaDose")
    actual = acu.get("caso_actual")
    filas, negritas = [], set()
    for i, p in enumerate(acu["procedimientos"]):
        filas.append([_fecha_corta(p["fecha_procedimiento"]) + (f" {p['hora_inicio'][:5]}" if p.get("hora_inicio") else ""),
                      textwrap.shorten(p.get("procedimiento") or NO_CONSTA, 46, placeholder="…"),
                      _superficie(p.get("superficie")),
                      f"{_num(p['psd_gy'])} Gy" + ("  (este informe)" if p["caso_id"] == actual else "")])
        if p["caso_id"] == actual:
            negritas |= {(i, j) for j in range(4)}
    columnas = [(MARGEN + 0.05, "left"), (MARGEN + 1.35, "left"), (MARGEN + 4.4, "left"), (A4[0] - MARGEN - 0.05, "right")]
    h.tabla(filas, columnas, cabecera=["Fecha", "Procedimiento", "Superficie", "PSD"], negritas=negritas)
    h.seccion("Dosis total de todos los procedimientos")
    if acu["mapas_sumados_cara_a_cara"]:
        g = next(g for g in acu["grupos_por_superficie"] if g["psd_acumulada_gy"] == acu["psd_acumulada_gy"])
        h.campos([[("PSD acumulada", f"{_num(acu['psd_acumulada_gy'])} Gy", .25),
                   ("Suma de las PSD", f"{_num(acu['suma_psd_gy'])} Gy", .25),
                   ("Piel ≥ 2 Gy", f"{_num(g['area_2gy_cm2'], 0)} cm²", .17),
                   ("Piel ≥ 3 Gy", f"{_num(g['area_3gy_cm2'], 0)} cm²", .17),
                   ("Piel ≥ 5 Gy", f"{_num(g['area_5gy_cm2'], 0)} cm²", .16)]])
        h.y += 0.08
        h.parrafo("Los mapas de dosis de todos los procedimientos se calcularon sobre la misma superficie y se han "
                  "sumado punto a punto. La PSD acumulada es el máximo de esa suma; es menor que la suma de las PSD "
                  "cuando los máximos de cada procedimiento no caen en el mismo sitio.", size=8, color=GRIS, interlinea=1.35)
    else:
        h.campos([[("Suma de las PSD (cota superior)", f"{_num(acu['suma_psd_gy'])} Gy", .5),
                   ("Procedimientos", str(acu["n_procedimientos"]), .5)]])
        h.y += 0.08
        h.parrafo("Los procedimientos se calcularon sobre superficies distintas (maniquí o TC diferentes), así que los "
                  "mapas no se pueden sumar punto a punto. La suma de las PSD es una cota superior conservadora de la "
                  "dosis acumulada; la figura muestra solo los procedimientos que comparten superficie.",
                  size=8, color=GRIS, interlinea=1.35)
    from io import BytesIO
    from dermadose.acumulado import _figura
    carpeta = acu.get("carpeta")
    mapa = Path(carpeta)/"mapa_dosis_acumulada.npz" if carpeta else None
    img = None
    if mapa and mapa.is_file():
        import matplotlib.image as mpimg
        with np.load(mapa, allow_pickle=False) as datos, BytesIO() as imagen:
            if {"faces", "vertices_mm", "normals"} <= set(datos.files):
                _figura(imagen, {"mapa": datos, "dosis": datos["dose_gy"]}, acu)
                if imagen.tell():
                    imagen.seek(0)
                    img = mpimg.imread(imagen, format="png")
    elif carpeta:
        # Los acumulados de versiones anteriores pueden conservar solo la figura.
        anterior = Path(carpeta)/"mapa_acumulado.png"
        if anterior.is_file():
            import matplotlib.image as mpimg
            img = mpimg.imread(anterior)
    if img is not None:
        alto_max = A4[1] - h.y - 1.55
        ancho = min(ANCHO, alto_max*img.shape[1]/img.shape[0])
        alto = ancho*img.shape[0]/img.shape[1]
        h.y += 0.12
        ax = fig.add_axes([(A4[0] - ancho)/2/A4[0], 1 - (h.y + alto)/A4[1], ancho/A4[0], alto/A4[1]])
        ax.imshow(img); ax.axis("off")
        h.y += alto + 0.08
        h.parrafo("Figura 4. Dosis en piel acumulada: suma de los mapas de los procedimientos de la tabla.",
                  size=7.5, color=GRIS, interlinea=1.3)
    _pie(fig, caso, 3)
    pdf.savefig(fig); plt.close(fig)


def generar_informe(resultados, *, rdsr=None, salida=None, equipo: dict | None = None,
                    centro: str | None = None, datos: dict | None = None, acumulado: dict | None = None) -> Path:
    """Escribe ``informe_dosimetrico.pdf`` (o ``salida``) en la carpeta de resultados.

    ``datos`` completa lo que el RDSR no trae (véase ``CAMPOS_DATOS``). Si existe
    ``datos_informe.json`` en la carpeta del caso o en la de resultados, se lee primero y
    ``datos`` lo sobrescribe.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    resultados = Path(resultados)
    caso = cargar_caso(resultados, Path(rdsr) if rdsr else None, equipo)
    if acumulado and acumulado.get("n_procedimientos", 0) > 1:
        caso["acumulado"] = acumulado
        caso["n_paginas"] = 4
    try:
        completos = leer_datos_informe(resultados)
    except ValueError as exc:
        import sys
        print(f"AVISO: {exc}. El informe se genera sin esos datos.", file=sys.stderr)
        completos = {}
    completos.update({k: v for k, v in (datos or {}).items() if v})
    return _escribir(caso, resultados, salida, centro or completos.get("centro"), completos)


CAMPOS_DATOS = ("paciente", "sexo", "edad", "peso", "talla", "procedimiento", "nrd", "region", "medico", "sala", "centro")


def leer_datos_informe(resultados) -> dict:
    """Datos del caso que no están en el RDSR, de ``datos_informe.json`` (carpeta del caso o de resultados)."""
    resultados = Path(resultados)
    for ruta in (resultados/"datos_informe.json", resultados.parent/"datos_informe.json"):
        if ruta.is_file():
            try:
                datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"No se pudo leer {ruta}: {exc}") from None
            desconocidos = sorted(set(datos) - set(CAMPOS_DATOS) - {"_ayuda"})
            if desconocidos:
                raise ValueError(f"{ruta}: campos desconocidos {desconocidos}; admitidos: {', '.join(CAMPOS_DATOS)}")
            return {k: str(v) for k, v in datos.items() if k in CAMPOS_DATOS and v not in (None, "")}
    return {}


def _escribir(caso, resultados, salida, centro, datos):
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    vistas = _vistas(caso)
    fecha = min((e["t"] for e in caso["eventos"] if e["t"]), default=None)
    sello = (caso["audit"].get("rdsr_sha256") or "000000")[:6].upper()
    informe_id = f"DD-{fecha:%Y%m%d}-{sello}" if fecha else f"DD-{sello}"
    caso["informe_id"] = informe_id
    salida = Path(salida) if salida else Path(resultados)/"informe_dosimetrico.pdf"
    estilo = {"font.family": "serif", "font.serif": FUENTES, "mathtext.fontset": "stix", "pdf.fonttype": 42,
              "axes.unicode_minus": False}
    with plt.rc_context(estilo), PdfPages(salida) as pdf:
        _hoja_resumen(pdf, caso, vistas, informe_id, centro, datos)
        _hoja_informe(pdf, caso, vistas, informe_id, centro)
        if caso.get("acumulado"):        # solo si el paciente tiene varios procedimientos
            _hoja_acumulada(pdf, caso, informe_id, centro)
        _hoja_efectos(pdf, caso, informe_id, centro, datos)
        info = pdf.infodict()
        info["Title"] = f"Informe dosimétrico {informe_id}"
        info["Creator"] = f"DermaDose {caso['audit'].get('software_version', '')}"
    incrustar_en_visor(Path(resultados)/"mapa_3d_interactivo.html", salida)
    return salida


def incrustar_en_visor(visor: Path, pdf: Path) -> bool:
    """Mete el PDF en el botón «Descargar informe dosimétrico» del visor 3D, que queda autónomo.

    El visor se escribe antes que el informe; si no se puede incrustar, el botón sigue apuntando a
    ``informe_dosimetrico.pdf`` en la misma carpeta.
    """
    import base64
    import re
    if not Path(visor).is_file() or not Path(pdf).is_file():
        return False
    html = Path(visor).read_text(encoding="utf-8")
    datos = "data:application/pdf;base64," + base64.b64encode(Path(pdf).read_bytes()).decode("ascii")
    nuevo, n = re.subn(r'(<a id="descargar-informe"[^>]*?href=")[^"]*(")', lambda m: m.group(1) + datos + m.group(2),
                       html, count=1)
    if n:
        Path(visor).write_text(nuevo, encoding="utf-8")
    return bool(n)


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Genera el informe dosimétrico en PDF de un caso ya calculado.")
    p.add_argument("resultados", type=Path, help="Carpeta de resultados del caso")
    p.add_argument("--rdsr", type=Path, help="RDSR del caso (por defecto, el de seleccion_entrada.json)")
    p.add_argument("--salida", type=Path)
    p.add_argument("--procedimiento", help="Tipo de procedimiento, si el RDSR no lo trae")
    p.add_argument("--medico", help="Profesional responsable, si el RDSR no lo trae")
    p.add_argument("--paciente", help="Identificación del paciente (p. ej., NHC)")
    a = p.parse_args(argv)
    datos = {k: v for k, v in (("procedimiento", a.procedimiento), ("medico", a.medico),
                               ("paciente", a.paciente)) if v}
    ruta = generar_informe(a.resultados, rdsr=a.rdsr, salida=a.salida, datos=datos)
    print(f"Informe: {ruta}")
    return 0
