# Maniquíes antropomórficos y datos del paciente

Los maniquíes del programa son los de referencia de malla de la ICRP, solo su superficie externa
de piel, en `dermadose/data`:

- **Adultos** (Publicación 145): hombre (`icrp145_am`) y mujer (`icrp145_af`).
- **Pediátricos** (Publicación 156): niño y niña de 0 (recién nacido), 1, 5, 10 y 15 años
  (`icrp156_00m`, `icrp156_00f`, … `icrp156_15f`).

Se eligen por la edad y el sexo del paciente; sin sexo conocido, el masculino, con aviso. El XCAT
queda solo para pruebas y la demostración (`--mesh xcat`).

## Qué maniquí se usa según la edad

Cada maniquí cubre un intervalo de edad, con los límites a medio camino entre las edades de
referencia (el límite inferior entra, el superior no):

| Edad del paciente | Maniquí | Talla y masa de referencia (ICRP 89) |
|---|---|---|
| 0 a 6 meses | recién nacido (`00`) | 51 cm · 3,5 kg |
| 6 meses a 3 años | 1 año (`01`) | 76 cm · 10 kg |
| 3 a 7,5 años | 5 años (`05`) | 109 cm · 19 kg |
| 7,5 a 12,5 años | 10 años (`10`) | 138 cm · 32 kg |
| 12,5 a 18 años | 15 años (`15`) | niño 167 cm · 56 kg; niña 161 cm · 53 kg |
| 18 años o más | adulto (`AM`, `AF`) | hombre 176 cm · 73 kg; mujer 163 cm · 60 kg |

Por ejemplo, un niño de 9 u 11 años usa el de 10; uno de 13, el de 15; uno de 2, el de 1.

**Sin edad conocida** (RDSR anonimizado sin `datos_informe.json`) se usan solo los adultos, salvo
que la talla (< 150 cm) o el peso (< 40 kg) indiquen un niño: entonces se elige entre todos el más
próximo en tamaño, con aviso. Conviene indicar la edad en `datos_informe.json` (`"edad": 9`, o
`"edad": "006M"` para 6 meses).

Los maniquíes pediátricos no se escalan al tamaño del paciente: un niño de 9 años alto se calcula con
el de 10 años de referencia.

## Cómo se generaron las mallas

`herramientas/exportar_piel_mrcp.py` toma el grupo `12200_Skin_surface` del OBJ de la ICRP, lo pasa
de cm a mm sin rotar (LPS), lo subdivide hasta aristas de 5 mm y calcula el anclaje de los hombros.
Con `MRCP_AM.obj` reproduce exactamente `icrp145_am` (mismas caras, volumen y anclaje). Cada JSON
guarda la huella del OBJ de origen, la talla medida en la malla y su área y volumen. El recién nacido
mide 48 cm de vértice a talón en la malla (postura de la ICRP) frente a 51 cm de referencia.

## Colocación del maniquí en el tablero

- **Cabeza–pies:** la parte superior de los hombros (punto `posterior_shoulder_midline_mm` del JSON
  del maniquí, a la altura de las cabezas humerales) queda a `patient.shoulders_from_head_edge_mm`
  del borde de cabecera del tablero: 400 mm por defecto, como Radimetrics. `--distancia-hombros-mm`
  lo cambia en un cálculo. Con los pies primero (postura del RDSR), los pies en el borde. Para
  probar otra posición se usa «Mover paciente».
- **Lateral:** centrado en el tablero (punto medio de su anchura).
- **Vertical:** apoyado en la colchoneta por el punto más posterior de la **espalda**: la franja
  de ±100 mm de la línea media (menos en los maniquíes pediátricos, en proporción a la estatura)
  entre el ombligo y la parte superior de los hombros. No cuentan las manos de los brazos
  colgando, que en el ICRP AM son el punto más posterior de toda la malla, ni los glúteos. En el
  ICRP AM el apoyo queda en la región dorsal, unos 12 cm bajo los hombros. Se ignora además el
  1 cm² más profundo, como en la comprobación de apoyo. Sin ombligo documentado (maniquíes de la
  Publicación 156) la franja baja hasta el 23 % de la estatura bajo los hombros.

Los campos antiguos `patient.phantom_anchor` y `patient.head_from_head_edge_mm` ya no se usan: un perfil
que los traiga se acepta y se ignoran.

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
