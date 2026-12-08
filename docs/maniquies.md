# Maniquíes antropomórficos y datos del paciente

Desde la versión 0.20.0 los maniquíes del programa son los adultos de referencia de la ICRP
(Publicación 145), hombre (`icrp145_am`) y mujer (`icrp145_af`): solo su superficie externa
de piel, en `dermadose/data`. Se eligen por el sexo del paciente; sin sexo conocido, el
hombre, con aviso. El XCAT queda solo para pruebas y la demostración (`--mesh xcat`).

## Colocación del maniquí en el tablero

- **Cabeza–pies:** el extremo del cuerpo que entra primero queda en el borde de cabecera del
  tablero: el vértice de la cabeza con la cabeza primero y los pies con los pies primero
  (postura del RDSR). `patient.head_from_head_edge_mm` en el perfil o `--distancia-cabeza-mm`
  lo separan del borde; 0 por defecto.
- **Lateral:** centrado en el tablero (punto medio de su anchura).
- **Vertical:** apoyado en la colchoneta por el punto más posterior del tronco, dentro de
  ±150 mm de la línea media. Los brazos colgando no cuentan: en el ICRP AM las manos quedan
  17 mm por debajo de las nalgas y, si apoyaran ellas, la espalda flotaría sobre la
  colchoneta. Se ignora además el 1 cm² más profundo, como en la comprobación de apoyo.

Con `patient.phantom_anchor: "shoulders"` el maniquí se ancla por la parte superior de los hombros
(el punto `posterior_shoulder_midline_mm` de su JSON) a `patient.shoulders_from_head_edge_mm` del borde
de cabecera, en lugar de por la cabeza. Es como coloca Radimetrics sus maniquíes cuando se configura la
«shoulder to table head distance»; lo usa el perfil `equipos/azurion_hemodinamica_1_radimetrics.json`.

Con la TC del paciente se mantiene la colocación por `registro_tc.json` o por el punto diana.

## Datos del paciente

DermaDose toma sexo, edad, peso y talla de, por orden de preferencia:

1. `datos_informe.json` de la carpeta del caso: `sexo` («M»/«F», «varón», «mujer»…), `edad` (años o edad DICOM como `045Y`), `peso` (kg) y `talla` (cm).
2. El RDSR: plantilla TID 10030 (Subject Age 121033, Subject Sex 121032, peso LN 29463-7, talla LN 8302-2).
3. La cabecera DICOM del RDSR: PatientSex, PatientAge, PatientWeight, PatientSize.

Los RDSR anonimizados suelen llegar sin estos datos. El resultado y el origen de cada valor se guardan en `resultados/seleccion_entrada.json` → `patient`.

## Elección del maniquí (`--mesh auto`)

```
python -m dermadose.caso CARPETA_DEL_CASO --mesh icrp [--maniquies CARPETA]   # también --mesh auto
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
