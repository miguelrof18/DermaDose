"""Perfiles completos para los tests: cada perfil es independiente (sin herencia), así que los tests que
solo quieren cambiar unos campos parten del perfil genérico sintético entero."""
import json

from dermadose.entrada.profile import GENERIC, _merge


def completo(parcial: dict) -> dict:
    base = json.loads(GENERIC.read_text(encoding="utf-8"))
    if "beam" in parcial:          # el haz del test se toma tal cual: lo declarado es lo que se caracteriza
        base["beam"] = {}
        base["dosimetry"].pop("surface_factors")   # sin elección explícita: el ajuste decide
    return _merge(base, parcial)
