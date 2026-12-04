"""Selection and scaling of a computational phantom from patient data (Radimetrics method).

Follows Bayer's document "Selección del fantoma para dosis en piel"
(G.COM.RI.11.2016.0811, 2016):

1. Age group: newborn, infant, 4, 8 or 12 years (sex-neutral phantoms) or adult
   (15 years or older; female phantom if the patient is female, else male).
2. With height and weight: every phantom of the group is scaled in 3D to the
   patient's height and the one whose scaled mass is closest to the weight is
   chosen (at a tie, the smaller one).
3. With height and effective diameter but no weight: the same with the scaled
   diameter (diameter of the circle with the area of the cross-section at the
   navel).
4. Otherwise: the reference phantom of the group, unscaled.
5. Arms down by default; arms up for CHEST, ABD, THOR and PEL protocols or when
   the study description says so; arms down for HEAD, NECK and ORBIT.

The RDSR is the only input: sex, age, height, weight and the procedure text are
read from it, and every value records whether it came from the RDSR or from a
fallback rule (no age: adult; no sex: male; no height or weight: the reference
phantom of the group, unscaled).

The age limits between groups are not given in Bayer's document; DermaDose uses
the midpoints between the group ages (0, 1, 4, 8, 12 and 15 years).

The phantoms are listed in a library JSON (``data/fantomas/biblioteca.json``):
one entry per mesh, with its sex, age group, height, mass, effective diameter,
arm position and the posterior shoulder landmark used for placement. Users can
add the meshes of a full library (for example UF/NCI or ICRP 145) by writing
their own library file.
"""
from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import numpy as np

from .domain import InputError

LIBRARY = Path(__file__).resolve().parent/"data"/"fantomas"/"biblioteca.json"
AGE_GROUPS = ("newborn", "infant", "4y", "8y", "12y", "adult")
_GROUP_AGE = {"newborn": 0., "infant": 1., "4y": 4., "8y": 8., "12y": 12., "adult": 15.}
ARMS_UP_PROTOCOLS = ("CHEST", "ABD", "THOR", "PEL")
ARMS_DOWN_PROTOCOLS = ("HEAD", "NECK", "ORBIT")
ARMS_UP_WORDS = ("BRAZOS ARRIBA", "ARMS UP", "ARMS ABOVE")
ARMS_DOWN_WORDS = ("BRAZOS ABAJO", "ARMS DOWN")


@dataclass(frozen=True)
class Patient:
    sex: str | None = None          # "M", "F" or None
    age_years: float | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    diameter_cm: float | None = None
    description: str = ""


def age_group(age_years: float | None) -> str:
    """Group whose representative age is closest (adult from 15 years or if unknown)."""
    if age_years is None:
        return "adult"
    if age_years >= 15:
        return "adult"
    ages = [(g, a) for g, a in _GROUP_AGE.items() if g != "adult"]
    return min(ages, key=lambda ga: (abs(ga[1] - age_years), ga[1]))[0]


def arms_position(description: str) -> tuple[str, str]:
    text = (description or "").upper()
    if any(w in text for w in ARMS_UP_WORDS):
        return "up", "descripción del estudio"
    if any(w in text for w in ARMS_DOWN_WORDS):
        return "down", "descripción del estudio"
    words = set(re.findall(r"[A-Z]+", text))
    if any(p in words or any(w.startswith(p) for w in words) for p in ARMS_DOWN_PROTOCOLS):
        return "down", "protocolo de cabeza o cuello"
    if any(p in words or any(w.startswith(p) for w in words) for p in ARMS_UP_PROTOCOLS):
        return "up", "protocolo de tórax, abdomen o pelvis"
    return "down", "por defecto"


def load_library(path: Path | None = None) -> list[dict]:
    path = Path(path) if path else LIBRARY
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for entry in data["phantoms"]:
        if entry.get("age_group") not in AGE_GROUPS or entry.get("sex") not in ("M", "F", "neutral"):
            raise InputError(f"Biblioteca de fantomas: entrada {entry.get('id')} con grupo o sexo inválido.")
        mesh = Path(entry["mesh"])
        out.append({**entry, "mesh": str(mesh if mesh.is_absolute() else (path.parent/mesh).resolve())})
    return out


def select_phantom(patient: Patient, library: list[dict]) -> dict:
    """Bayer's rule; returns the entry, the scale factor and how it was chosen."""
    group = age_group(patient.age_years)
    if group == "adult":
        sex = "F" if patient.sex == "F" else "M"
        candidates = [p for p in library if p["age_group"] == "adult" and p["sex"] == sex]
    else:
        sex = "neutral"
        candidates = [p for p in library if p["age_group"] == group]
    if not candidates:
        raise InputError(f"La biblioteca no tiene fantomas del grupo {group}"
                         + (f" ({'mujer' if sex == 'F' else 'hombre'})" if group == "adult" else "")
                         + ". Añada sus mallas a la biblioteca.")
    arms, arms_reason = arms_position(patient.description)
    same_arms = [p for p in candidates if p.get("arms") == arms]
    warnings = []
    if same_arms:
        candidates = same_arms
    else:
        warnings.append(f"No hay fantoma con brazos {'arriba' if arms == 'up' else 'abajo'} en el grupo; "
                        "se usa el disponible.")
    h = patient.height_cm
    if h and patient.weight_kg:
        key, target = "mass_kg", patient.weight_kg
        method = "estatura y peso"
    elif h and patient.diameter_cm:
        key, target = "diameter_cm", patient.diameter_cm
        method = "estatura y diámetro"
    else:
        key = None
    rows = []
    if key is not None:
        for p in candidates:
            if p.get(key) is None:
                continue
            s = h/float(p["height_cm"])
            scaled = float(p[key])*(s**3 if key == "mass_kg" else s)
            rows.append((abs(scaled - target), scaled, p, s))
    if rows:
        best = min(rows, key=lambda r: (round(r[0], 6), r[1]))      # tie: the smaller phantom
        _, scaled, chosen, scale = best
        report = {"method": method, "scaled_value": scaled, "target_value": target, "quantity": key}
    else:
        references = [p for p in candidates if p.get("reference")] or candidates
        chosen = min(references, key=lambda p: abs(float(p["height_cm"]) - float(np.median(
            [c["height_cm"] for c in candidates]))))
        scale = 1.0
        missing = [n for n, v in (("estatura", h), ("peso o diámetro", patient.weight_kg or patient.diameter_cm))
                   if not v]
        report = {"method": "fantoma de referencia del grupo (faltan " + " y ".join(missing) + ")"}
        if key is not None:
            warnings.append(f"Ningún fantoma del grupo declara {key}; se usa el de referencia.")
    sources = patient_data_sources(patient)
    return {"phantom": chosen, "scale": scale, "age_group": group, "sex": sex, "arms": arms,
            "arms_reason": arms_reason, "candidates": len(candidates), **report, "warnings": warnings,
            "patient_data": sources["datos"], "patient_data_source": sources["fuente"],
            "fallbacks": sources["respaldos"]}


def patient_from_rdsr(header: dict) -> Patient:
    """Patient data from the RDSR header only: the RDSR is the single input.

    There is no other source and no manual override; a value that the RDSR does
    not give is left empty and the selection applies its fallback rule.
    """
    return Patient(sex=header.get("sex"), age_years=header.get("age_years"), height_cm=header.get("height_cm"),
                   weight_kg=header.get("weight_kg"), diameter_cm=None, description=header.get("description", ""))


def patient_data_sources(patient: Patient) -> dict:
    """Where each value used for the selection comes from: the RDSR or a fallback rule."""
    group = age_group(patient.age_years)
    rows = {}

    def put(name, value, rule):
        rows[name] = ({"valor": value, "fuente": "rdsr"} if value is not None
                      else {"valor": None, "fuente": "respaldo", "regla": rule})

    put("edad_anios", patient.age_years, "sin edad: maniquí adulto")
    put("sexo", patient.sex, "sin sexo: maniquí masculino" if group == "adult"
        else "sin sexo: no se usa (maniquí pediátrico sin sexo)")
    put("altura_cm", patient.height_cm, "sin altura: maniquí de referencia del grupo, sin escalar")
    put("peso_kg", patient.weight_kg, "sin peso: maniquí de referencia del grupo, sin escalar")
    sources = {r["fuente"] for r in rows.values()}
    overall = "rdsr" if sources == {"rdsr"} else ("respaldo" if sources == {"respaldo"} else "rdsr_y_respaldo")
    return {"datos": rows, "fuente": overall,
            "respaldos": [r["regla"].replace(":", " en el RDSR:", 1) for r in rows.values() if r["fuente"] == "respaldo"]}


def parse_age(value: str | None) -> float | None:
    """DICOM Age String (nnnD, nnnW, nnnM, nnnY) in years."""
    if not value:
        return None
    m = re.fullmatch(r"\s*(\d{1,3})([DWMY])\s*", str(value).upper())
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return n/{"D": 365.25, "W": 52.18, "M": 12., "Y": 1.}[unit]


def _read_stl(path: Path) -> np.ndarray:
    data = path.read_bytes()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        v = [list(map(float, line.split()[1:4])) for line in data.decode(errors="ignore").splitlines()
             if line.strip().startswith("vertex")]
        return np.asarray(v, dtype=float).reshape(-1, 3, 3)
    n = struct.unpack("<I", data[80:84])[0]
    rec = np.frombuffer(data[84:84 + 50*n], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    return rec["v"].reshape(-1, 3, 3).astype(float)


def _write_stl(path: Path, triangles: np.ndarray) -> None:
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(triangles), dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    rec["n"] = normals
    rec["v"] = triangles.reshape(-1, 9)
    path.write_bytes(b"DermaDose scaled phantom".ljust(80, b" ") + struct.pack("<I", len(triangles)) + rec.tobytes())


def write_scaled_phantom(selection: dict, destination: Path) -> Path:
    """Scale the chosen mesh about its origin and write STL + metadata JSON; returns the STL path."""
    p, s = selection["phantom"], float(selection["scale"])
    source = Path(p["mesh"])
    meta_src = json.loads(source.with_suffix(".json").read_text(encoding="utf-8"))
    triangles = _read_stl(source)*s
    destination.mkdir(parents=True, exist_ok=True)
    out = destination/f"fantoma_{p['id']}_x{s:.3f}.stl"
    _write_stl(out, triangles)
    digest = sha256(out.read_bytes()).hexdigest()
    meta = {**meta_src, "mesh_file": out.name, "mesh_sha256": digest,
            "posterior_shoulder_midline_mm": [s*float(x) for x in meta_src["posterior_shoulder_midline_mm"]],
            "phantom_selection": {k: v for k, v in selection.items() if k != "phantom"}
            | {"phantom_id": p["id"], "source_mesh": source.name,
               "source_mesh_sha256": sha256(source.read_bytes()).hexdigest(),
               "method_reference": "Bayer G.COM.RI.11.2016.0811 (2016), selección del fantoma para dosis en piel"}}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def describe(selection: dict) -> str:
    p = selection["phantom"]
    text = (f"Fantoma {p['id']} ({p['description']}), grupo {selection['age_group']}, brazos "
            f"{'arriba' if selection['arms'] == 'up' else 'abajo'} ({selection['arms_reason']}); "
            f"{selection['method']}")
    if selection["scale"] != 1.0:
        text += f"; escalado ×{selection['scale']:.3f} en 3D"
    source = {"rdsr": "todos del RDSR", "respaldo": "ninguno en el RDSR, reglas de respaldo",
              "rdsr_y_respaldo": "parte del RDSR, parte de reglas de respaldo"}.get(selection.get("patient_data_source"))
    if source:
        text += f"; datos del paciente: {source}"
    return text
