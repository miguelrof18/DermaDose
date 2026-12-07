"""Retrodispersión dentro y fuera del campo con un núcleo radial calibrado con las tablas k_BS.

Formalismo (docs/dispersion_fuera_campo.md):

    D(p) = k_f · [P(p) + S(p)],   S(p) = a · ∫ P(q) g(|p − q|) dA_q,
    g(r) = exp(−r/λ) / (2πλ r)    (núcleo normalizado: ∫ g dA = 1)

- P es el kerma incidente libre en aire (Ka,r · inverso del cuadrado · CF · perfil ·
  mesa): solo existe dentro del campo.
- λ se ajusta, para la calidad de haz de cada evento, a la curva k_BS(lado) de las
  tablas activas (Benmakhlouf 2011 o las derivadas con SpekPy).
- a se fija para que, en el centro de un campo uniforme del tamaño del evento,
  S = (k_BS − 1)·P con el k_BS de esas mismas tablas.

Las tablas siguen dando cuánta retrodispersión hay (k_BS) y el paso a agua (k_f);
el núcleo solo decide dónde cae: menos en los bordes, algo fuera del campo.
Desactivado, la dosis es k_f · k_BS · P como antes.

Aproximaciones: distancias medidas en el plano perpendicular al haz (sin
corrección de oblicuidad ni curvatura), núcleo del agua semiinfinita, receptores
limitados a la piel del lado de entrada visible desde el foco dentro de un margen.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.signal import fftconvolve

from dermadose.domain import InputError

SHAPES = ("exponential_over_r",)
KEYS = {"enabled", "shape", "margin_mm", "grid_mm", "length_cm", "notes"}
MAX_GRID_CELLS = 1536  # per axis; beyond this the grid step grows
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(48)


@dataclass(frozen=True)
class KernelSettings:
    shape: str = "exponential_over_r"
    margin_mm: float = 100.
    grid_mm: float | None = None
    length_cm: float | None = None

    def describe(self) -> dict:
        return {"enabled": True, **asdict(self)}


def parse_settings(raw: dict) -> KernelSettings | None:
    """Kernel options of an internal configuration; None when disabled."""
    spec = raw.get("scatter_kernel")
    if spec is None or spec is False:
        return None
    if spec is True:
        spec = {}
    if not isinstance(spec, dict):
        raise InputError("scatter_kernel debe ser true, false o un objeto de opciones.")
    extra = set(spec) - KEYS
    if extra:
        raise InputError(f"scatter_kernel: opciones desconocidas {sorted(extra)}; válidas {sorted(KEYS)}.")
    enabled = spec.get("enabled", True)
    if not isinstance(enabled, bool):
        raise InputError("scatter_kernel.enabled debe ser true o false.")
    if not enabled:
        return None
    shape = spec.get("shape", "exponential_over_r")
    if shape not in SHAPES:
        raise InputError(f"scatter_kernel.shape {shape!r}: formas admitidas {list(SHAPES)}.")

    def number(name, default, low, high):
        value = spec.get(name, default)
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise InputError(f"scatter_kernel.{name} debe ser un número.") from exc
        if not math.isfinite(value) or not low <= value <= high:
            raise InputError(f"scatter_kernel.{name} fuera de [{low:g}, {high:g}].")
        return value

    return KernelSettings(shape, number("margin_mm", 100., 0., 300.), number("grid_mm", None, 0.5, 20.),
                          number("length_cm", None, 0.2, 30.))


def inside_fraction(half_x, half_y, length, circular=False):
    """Fraction of the normalised kernel that falls inside a centred field.

    (1/2π)∫(1 − exp(−R(θ)/λ)) dθ, with R(θ) the distance from the centre to the
    field edge (rectangle, or ellipse when ``circular``). All lengths in the
    same unit. Vectorised over ``length``.
    """
    a, b = float(half_x), float(half_y)
    length = np.asarray(length, dtype=float)
    if circular:
        theta = (np.pi/4)*(_NODES + 1)  # [0, π/2]
        radius = 1/np.sqrt((np.cos(theta)/a)**2 + (np.sin(theta)/b)**2)
        inner = np.sum(_WEIGHTS*(1 - np.exp(-radius/length[..., None])), axis=-1)*(np.pi/4)
        return 4*inner/(2*np.pi)
    split = math.atan2(b, a)
    t1 = (split/2)*(_NODES + 1)
    t2 = split + ((np.pi/2 - split)/2)*(_NODES + 1)
    r1, r2 = a/np.cos(t1), b/np.sin(t2)
    i1 = np.sum(_WEIGHTS*(1 - np.exp(-r1/length[..., None])), axis=-1)*(split/2)
    i2 = np.sum(_WEIGHTS*(1 - np.exp(-r2/length[..., None])), axis=-1)*((np.pi/2 - split)/2)
    return 4*(i1 + i2)/(2*np.pi)


def fit_length(sides_cm, k_bs) -> dict:
    """λ (cm) and asymptotic backscatter B of k_BS(s) − 1 = B·F(s, λ) for square fields.

    For a fixed λ the amplitude is linear, so only λ is searched.
    """
    sides = np.asarray(sides_cm, dtype=float)
    target = np.asarray(k_bs, dtype=float) - 1
    if len(sides) < 3 or np.any(target <= 0) or not np.all(np.isfinite(target)):
        raise InputError("Núcleo de dispersión: la curva k_BS(lado) no permite ajustar λ (pocos puntos o k_BS ≤ 1).")

    def amplitude(length):
        f = np.array([inside_fraction(s/2, s/2, length) for s in sides]).ravel()
        return f, float(f @ target/(f @ f))

    def cost(length):
        f, scale = amplitude(length)
        return float(np.sum((scale*f - target)**2))

    best = minimize_scalar(cost, bounds=(0.2, 30.), method="bounded", options={"xatol": 1e-4})
    length = float(best.x)
    f, scale = amplitude(length)
    residual = (1 + scale*f)/(1 + target) - 1
    return {"length_cm": length, "asymptotic_backscatter": scale,
            "max_relative_residual": float(np.max(np.abs(residual))),
            "sides_cm": sides.tolist(), "k_bs": (1 + target).tolist()}


def table_curve(ev, equipment, factors):
    """(sides_cm, k_bs) of the active tables at this event's beam quality, or None."""
    provider = equipment.surface_factor_provider
    if provider is not None:
        tables = provider.dataset.tables.get("clinical") or {}
        if not tables:
            return None
        sides = next(iter(tables.values())).nodes["field_side_cm"]
        pair = provider.evaluate_event(ev, np.asarray(sides, dtype=float)**2)
        return np.asarray(sides, dtype=float), np.asarray(pair.k_bs, dtype=float).ravel()
    bsf = factors.get("bsf")
    if bsf is None or bsf.axes is None or "field_area_cm2" not in bsf.axes:
        return None
    areas = np.asarray(bsf.axes["field_area_cm2"], dtype=float)
    context = {"kvp": ev.kvp, "filtration_mm_cu": ev.filtration_mm_cu, "field_area_cm2": areas,
               "table_angle_deg": 0., "skin_angle_deg": 0., "field_fraction_x": 0., "field_fraction_y": 0.,
               "patient_thickness_mm": float(equipment.patient.get("thickness_mm", 0.))}
    return np.sqrt(areas), np.asarray(bsf.evaluate(**context), dtype=float).ravel()


class Calibration:
    """λ per beam quality, fitted once per distinct k_BS curve."""

    def __init__(self, settings: KernelSettings):
        self.settings = settings
        self._fits: dict[tuple, dict] = {}

    def length_for(self, ev, equipment, factors) -> dict:
        if self.settings.length_cm is not None:
            return {"length_cm": self.settings.length_cm, "source": "configured"}
        curve = table_curve(ev, equipment, factors)
        if curve is None:
            raise InputError("Núcleo de dispersión: las tablas de k_BS no dependen del tamaño de campo; "
                             "declare scatter_kernel.length_cm.")
        sides_cm, k_bs = curve
        key = (tuple(np.round(sides_cm, 6)), tuple(np.round(k_bs, 8)))
        if key not in self._fits:
            self._fits[key] = {**fit_length(sides_cm, k_bs), "source": "fitted_to_active_k_bs_table"}
        return self._fits[key]


def _cell_kernel(nx, ny, h, length):
    """∫ g dA over each grid cell, for offsets −(n−1)..(n−1); g normalised, lengths in mm."""
    ix = np.arange(-(nx - 1), nx)
    iy = np.arange(-(ny - 1), ny)
    X, Y = np.meshgrid(ix*h, iy*h, indexing="ij")
    r = np.hypot(X, Y)
    with np.errstate(divide="ignore", invalid="ignore"):
        kernel = np.exp(-r/length)/(2*np.pi*length*r)*h*h
    # Cells near the origin: midpoint sub-sampling; the origin cell exactly.
    sub = (np.arange(11) + .5)/11 - .5
    sx, sy = np.meshgrid(sub*h, sub*h, indexing="ij")
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            if dx == 0 and dy == 0:
                continue
            rr = np.hypot(dx*h + sx, dy*h + sy)
            kernel[nx - 1 + dx, ny - 1 + dy] = np.mean(np.exp(-rr/length)/(2*np.pi*length*rr))*h*h
    kernel[nx - 1, ny - 1] = float(inside_fraction(h/2, h/2, length))
    return kernel


def _deposit(u, v, weight, origin, h, shape):
    """Cloud-in-cell deposit of ``weight`` at (u, v) onto a grid of cell size h."""
    grid = np.zeros(shape)
    fx, fy = (u - origin[0])/h, (v - origin[1])/h
    i0, j0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
    tx, ty = fx - i0, fy - j0
    for di, wx in ((0, 1 - tx), (1, tx)):
        for dj, wy in ((0, 1 - ty), (1, ty)):
            np.add.at(grid, (i0 + di, j0 + dj), weight*wx*wy)
    return grid


def _sample(grid, u, v, origin, h):
    fx, fy = (u - origin[0])/h, (v - origin[1])/h
    i0, j0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
    tx, ty = fx - i0, fy - j0
    return (grid[i0, j0]*(1 - tx)*(1 - ty) + grid[i0 + 1, j0]*tx*(1 - ty)
            + grid[i0, j0 + 1]*(1 - tx)*ty + grid[i0 + 1, j0 + 1]*tx*ty)


def receivers(ev, equipment, surface, geo, margin_mm):
    """Skin samples outside the field but within ``margin_mm`` of its edge, facing and seen by the source."""
    from dermadose.geometria.geometry import field_shape, patient_pose, table_shift
    from dermadose.geometria.raytrace import first_hits, visible_faces, _projective_enabled
    b = geo.beam
    delta = geo.room_points_mm - b.source_mm
    depth = delta @ b.direction
    rotation, translation = patient_pose(equipment, table_shift(ev, equipment))
    normals = surface.normals @ rotation.T
    front = np.einsum("ij,ij->i", normals, -delta) > 1e-9
    half_x = float(ev.field_width_mm)*depth/(2*b.reference_distance_mm) + margin_mm
    half_y = float(ev.field_height_mm)*depth/(2*b.reference_distance_mm) + margin_mm
    u, v = delta @ b.transverse_x, delta @ b.transverse_y
    near = front & (depth > 0) & (depth <= float(ev.sid_mm)) & ~geo.visible_mask
    if field_shape(ev) == "circular":
        near &= (u/half_x)**2 + (v/half_y)**2 <= 1.
    else:
        near &= (np.abs(u) <= half_x) & (np.abs(v) <= half_y)
    ids = np.flatnonzero(near)
    if surface.kind == "mesh" and len(ids):
        source_local = (b.source_mm - translation) @ rotation
        mesh = surface.mesh
        projected = (visible_faces(mesh.vertices, mesh.faces, mesh.face_normals, source_local, ids)
                     if _projective_enabled() else None)
        if projected is not None:
            ids = ids[projected[0]]
        else:
            first, _ = first_hits(mesh, source_local, surface.points_mm[ids])
            ids = ids[first == ids]
    return ids


def scatter(ev, equipment, surface, geo, primary, k_bs_reference, length_cm, settings, receiver_ids):
    """Backscatter map S (same units as ``primary``) and its audit."""
    from dermadose.geometria.geometry import field_shape
    b = geo.beam
    mask = geo.visible_mask
    delta = geo.room_points_mm - b.source_mm
    depth = delta @ b.direction
    u, v = delta @ b.transverse_x, delta @ b.transverse_y
    cos_skin = np.clip(np.cos(np.radians(geo.skin_angle_deg)), 0., 1.)
    weight = primary[mask]*surface.area_mm2[mask]*cos_skin[mask]  # kerma × area normal to the beam
    targets = np.concatenate([np.flatnonzero(mask), np.asarray(receiver_ids, dtype=int)])
    h = settings.grid_mm
    if h is None:
        across = surface.area_mm2[mask]*cos_skin[mask]
        h = float(np.clip(math.sqrt(float(np.median(across[across > 0]))) if np.any(across > 0) else 2., 2., 10.))
    lo = np.array([u[targets].min(), v[targets].min()]) - 2*h
    hi = np.array([u[targets].max(), v[targets].max()]) + 2*h
    while np.any(np.ceil((hi - lo)/h) + 2 > MAX_GRID_CELLS):
        h *= 1.25
    shape = tuple(int(n) for n in np.ceil((hi - lo)/h) + 2)
    length = 10.*length_cm
    deposit = _deposit(u[mask], v[mask], weight/(h*h), lo, h, shape)
    convolved = fftconvolve(deposit, _cell_kernel(shape[0], shape[1], h, length), mode="same")
    reference_depth = float(np.median(depth[mask]))
    half_x = float(ev.field_width_mm)*reference_depth/(2*b.reference_distance_mm)
    half_y = float(ev.field_height_mm)*reference_depth/(2*b.reference_distance_mm)
    fraction = float(inside_fraction(half_x, half_y, length, field_shape(ev) == "circular"))
    amplitude = (float(k_bs_reference) - 1.)/fraction
    result = np.zeros(len(primary))
    result[targets] = amplitude*np.maximum(_sample(convolved, u[targets], v[targets], lo, h), 0.)
    return result, {"length_cm": float(length_cm), "amplitude": amplitude, "grid_mm": h,
                    "reference_depth_mm": reference_depth, "k_bs_reference": float(k_bs_reference),
                    "inside_fraction_reference": fraction, "receivers_outside_field": int(len(receiver_ids)),
                    "scatter_only_cells": int(np.count_nonzero(result[receiver_ids])) if len(receiver_ids) else 0}
