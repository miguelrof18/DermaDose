# Maniquíes antropomórficos y datos del paciente

## Datos del paciente

DermaDose toma sexo, edad, peso y talla de, por orden de preferencia:

1. `datos_informe.json` de la carpeta del caso: `sexo` («M»/«F», «varón», «mujer»…), `edad` (años o edad DICOM como `045Y`), `peso` (kg) y `talla` (cm).
2. El RDSR: plantilla TID 10030 (Subject Age 121033, Subject Sex 121032, peso LN 29463-7, talla LN 8302-2).
3. La cabecera DICOM del RDSR: PatientSex, PatientAge, PatientWeight, PatientSize.

Los RDSR anonimizados suelen llegar sin estos datos. El resultado y el origen de cada valor se guardan en `resultados/seleccion_entrada.json` → `patient`.

## Elección del maniquí (`--mesh auto`)

```
python -m dermadose.caso CARPETA_DEL_CASO --mesh auto [--maniquies CARPETA]
```

Cada maniquí es un STL en mm con un JSON del mismo nombre:

```json
{
  "mesh_file": "ICRP_AF.stl",
  "coordinate_system": "LPS",
  "length_unit": "mm",
  "posterior_shoulder_midline_mm": [x, y, z],
  "maniqui": {"nombre": "ICRP_AF", "sexo": "F", "edad_min": 18, "edad_max": 120, "peso_kg": 60, "talla_cm": 163}
}
```

`posterior_shoulder_midline_mm` es el anclaje con el que se coloca en el tablero (como en el XCAT: punto medio de la sección de hombros, sobre la piel posterior). Sin anclaje, el maniquí no entra en el catálogo.

Se buscan en `dermadose/data` (XCAT50), en cada `--maniquies` y en la variable de entorno `DERMADOSE_MANIQUIES`. Así pueden usarse mallas con licencia propia (p. ej. ICRP 145) sin copiarlas en el repositorio.

Criterios, en orden: edad dentro del intervalo del maniquí (por defecto, adulto: 18–120 años); mismo sexo (un maniquí sin sexo declarado vale si no hay otro); el más próximo en peso y talla (10 kg y 10 cm como unidad). Si un criterio deja la lista vacía se relaja y se avisa. Sin ningún dato del paciente se usa el XCAT50.

El XCAT50 distribuido no declara sexo, peso ni talla: solo se elige por defecto.
