"""Comprobar o caracterizar un perfil de equipo.

    python -m dermadose.perfil PERFIL.json [--interno]
    python -m dermadose.perfil PERFIL.json --caracterizar [--salida PERFIL2.json] [--tablas CARPETA]
"""
from dermadose.entrada.profile import main

if __name__ == "__main__":
    raise SystemExit(main())
