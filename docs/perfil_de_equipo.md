# Perfil de equipo

Un perfil de equipo es **un archivo JSON que caracteriza una sala**: geometría, mesa, tubo y factores dosimétricos. Cada dato de caracterización lleva su **valor, su estado y su fuente**, para que cualquiera sepa qué se midió en ese equipo y qué es un supuesto. Es la forma de adaptar DermaDose a otro equipo sin tocar el código.

```json
"table": {"transmission": {"normal": {
  "value": 0.80,
  "status": "measured",
  "source": "cámara de ionización, con y sin mesa, 80 kV, 5 puntos",
  "relative_standard_uncertainty": 0.02
}}}
```

## Estados de un dato

| Estado | Significado |
|---|---|
| `measured` | Medido en este equipo. |
| `manufacturer` | Dato de la documentación del fabricante o del propio equipo. |
| `literature` | Publicado para otro equipo o tipo de equipo. |
| `assumed` | Hipótesis sin respaldo. |

El estado no cambia el cálculo: sirve para que el informe diga qué parte del resultado descansa en medidas y qué parte en supuestos. `source` es obligatorio y no puede estar vacío.

## Cómo crear el perfil de tu equipo

1. Parte de un ejemplo. Si ya tienes un perfil en el formato anterior, conviértelo; todos sus datos quedan como `assumed` hasta que los revises:
   ```
   python -m skindose_verifier.equipment_profile migrate config/azurion_benmakhlouf_spekpy.json --out mi_equipo.json
   ```
   O copia [`config/azurion_perfil_v2.json`](../config/azurion_perfil_v2.json) y cambia los valores.
2. Sustituye cada dato por el de tu equipo y actualiza su `status` y su `source` según lo que hayas medido o consultado.
3. Comprueba el perfil:
   ```
   python -m skindose_verifier.equipment_profile check mi_equipo.json
   ```
   El informe lista cada dato con su estado, marca con `!` los supuestos y los de literatura con **cómo medirlos**, y enumera lo que no has declarado. Con `--json` da la misma información para otros programas.
4. Copia el perfil a la carpeta del caso, junto al RDSR y la superficie. El lanzador lo reconoce igual que los perfiles anteriores. Los perfiles del formato anterior siguen funcionando.

Los informes de cada cálculo incluyen `equipment_characterization`, con los datos y estados del perfil.

## Editar con ayuda del editor

El archivo de esquema [`equipment_profile.schema.json`](../skindose_verifier/data/equipment_profile.schema.json) describe todos los campos. En Visual Studio Code basta una línea al inicio del perfil para tener autocompletado, descripciones al pasar el ratón y errores marcados mientras escribes:

```json
"$schema": "../skindose_verifier/data/equipment_profile.schema.json",
```

Ajusta la ruta a donde esté el archivo. El esquema se genera desde la misma tabla de campos que usa el programa (`python -m skindose_verifier.equipment_profile schema --out esquema.json`).

## Estructura

Cinco secciones: `identification`, `geometry`, `table`, `tube` y `dosimetry`. La sección `tube` es opcional. Los comentarios son claves que empiezan por `_`. Un campo con nombre desconocido es un error, para que una errata no se ignore.

| Campo | Tipo | Obligatorio | Unidad | Qué es y cómo obtenerlo |
|---|---|---|---|---|
| `identification.manufacturer` | valor | sí | | Fabricante del equipo. |
| `identification.model` | valor | sí | | Modelo del equipo. |
| `identification.profile_version` | valor | sí | | Identificador de revisión del perfil. Permite reproducir el cálculo; cámbielo al modificar datos. |
| `identification.validation_status` | valor | sí | | Estado de caracterización o validación que declara este perfil (por ejemplo, research_not_validated). |
| `identification.description` | valor | no | | Texto libre: sala, fecha, quién caracterizó el equipo. |
| `geometry.source_to_isocenter_mm` | valor + estado + fuente | sí | mm | Distancia foco–isocentro. Documentación del fabricante o medida con cinta en la sala. El RDSR informa la distancia por evento. |
| `geometry.source_to_detector_mm` | valor + estado + fuente | sí | mm | Distancia de referencia foco–detector. Documentación del fabricante. El RDSR informa la distancia real de cada evento. |
| `geometry.source_to_irp_mm` | valor + estado + fuente | sí | mm | Distancia foco–punto de referencia intervencionista (IRP). Documentación del equipo o RDSR. No suponga una distancia fija desde el isocentro: depende del fabricante. |
| `geometry.field_reference` | valor | sí | | Plano al que se refieren las dimensiones del campo colimado en el RDSR. |
| `geometry.primary_sign` | valor | sí | | Signo del ángulo primario respecto a la convención interna. |
| `geometry.secondary_sign` | valor | sí | | Signo del ángulo secundario respecto a la convención interna. |
| `geometry.rotation_order` | valor | sí | | Orden de aplicación de los giros del arco. |
| `geometry.table_coordinates` | valor | sí | | Sistema de las posiciones de mesa del RDSR: relativas al isocentro o convencionales del equipo. |
| `geometry.isocenter_mm` | valor | no | mm | Coordenadas internas del isocentro. Por defecto, el origen. |
| `table.half_width_mm` | valor | no | mm | Semianchura del tablero. Obligatoria salvo que table.calibration la aporte. Medir el tablero con cinta. |
| `table.half_length_mm` | valor | no | mm | Semilongitud del tablero. Obligatoria salvo que table.calibration la aporte. Medir el tablero con cinta. |
| `table.plane_z_mm` | valor | no | mm | Altura del plano de la mesa en el modelo de referencia (solo sin registro TC). |
| `table.origin_mm` | valor | no | mm | Origen de referencia de la mesa (solo sin registro TC). |
| `table.matrix` | valor | no | | Matriz ortonormal de los ejes de la mesa al sistema interno (solo sin registro TC). |
| `table.calibration` | valor | no | | Calibración geométrica de la mesa para el registro TC → tablero → isocentro: objeto o ruta a un JSON. Con movimientos de un solo eje registrados en el RDSR: python -m skindose_verifier.table_calibration. |
| `table.transmission.normal` | valor + estado + fuente | sí | | Transmisión de mesa y colchoneta a incidencia normal (cociente de kerma con y sin mesa). Kerma en aire con cámara de ionización a distancia fija, con y sin mesa ni colchoneta en el haz, a varias tensiones (por ejemplo 60–120 kV) y con la filtración clínica. |
| `tube.model` | valor | no | | Modelo del tubo. |
| `tube.assembly` | valor | no | | Conjunto tubo-carcasa. |
| `tube.anode_material` | valor | no | | Material del ánodo. |
| `tube.anode_angle_deg` | valor + estado + fuente | no | ° | Ángulo del ánodo. Hoja de datos del conjunto del tubo. |
| `tube.focal_spots_mm` | valor | no | mm | Tamaños nominales de foco. |
| `tube.assembly_max_kvp` | valor | no | kV | Tensión máxima del conjunto. |
| `tube.fixed_effective_al_mm` | valor + estado + fuente | no | mm Al | Aluminio equivalente efectivo de la filtración fija, sin filtración añadida. Ajustar el aluminio efectivo a HVL medidas en el equipo sin filtración añadida, a varias tensiones. No es la filtración mínima del catálogo. |
| `tube.filtration_basis` | valor | no | | Base de la filtración efectiva declarada. |
| `tube.assembly_minimum_total_al_equivalent_mm` | valor | no | mm Al | Mínimo de Al equivalente total del conjunto (catálogo, no medido). |
| `tube.included_plate_al_mm` | valor | no | mm Al | Placa de filtro incluida. |
| `tube.inherent_al_equivalent_mm` | valor | no | mm Al | Al equivalente inherente del tubo. |
| `tube.collimator_label_al_equivalent_mm` | valor | no | mm Al | Al equivalente indicado en la etiqueta del colimador. |
| `tube.installation_verified` | valor | no | | Si los datos del tubo se han verificado en la instalación. |
| `tube.sources` | valor | no | | Documentos de los que proceden los datos del tubo. |
| `tube.output.reference_distance_mm` | valor | no | mm | Distancia de referencia del rendimiento del tubo. |
| `tube.output.yield_gy_per_mas` | valor + estado + fuente | no | Gy/mAs | Rendimiento del tubo a la distancia de referencia (estimación alternativa del kerma). Kerma en aire con cámara calibrada a la distancia de referencia, a varias tensiones, dividido entre los mAs. |
| `tube.heel` | valor | no | | Efecto talón calculado: tabla, eje ánodo-cátodo, sentido del cátodo y su procedencia. La orientación no se supone. Orientación del tubo: documentación del equipo. La tabla se genera con python -m skindose_verifier.heel. |
| `table.hardening` | valor | no | | Endurecimiento del haz por la mesa: tabla, aluminio equivalente y su procedencia. El aluminio equivalente no se supone. Aluminio equivalente de tablero y colchoneta: documentación de la mesa. La tabla se genera con python -m skindose_verifier.hardening. |
| `dosimetry.dose_medium` | valor | sí | | Medio de la dosis calculada. |
| `dosimetry.correction_factor` | valor + estado + fuente | sí | | Factor de corrección del kerma registrado (kerma medido / kerma informado en el IRP). Cámara calibrada en el IRP frente al Ka,r que informa el equipo, a varias tensiones y filtraciones. |
| `dosimetry.bsf` | valor + estado + fuente | no | | Factor de retrodispersión explícito (solo sin proveedor espectral surface_factors). |
| `dosimetry.f_skin` | valor + estado + fuente | no | | Conversión a piel explícita (solo sin proveedor espectral surface_factors). |
| `dosimetry.surface_factors` | valor | no | | Proveedor espectral de B y f. Con las mismas claves que el formato interno; inherent_al_mm admite el objeto valor/estado/fuente. Tablas derivadas del equipo: python -m skindose_verifier.spectral. |
| `dosimetry.rdsr_relative_standard_uncertainty` | valor + estado + fuente | no | | Incertidumbre estándar relativa del dato dosimétrico del RDSR. Si se omite, queda sin declarar. Certificado de calibración del medidor de producto kerma-área o criterio de aceptación del equipo. |
| `table.transmission.angular` | modelo + estado + fuente | sí | | Corrección angular de la transmisión. `constant` (valor fijo), `slab` (lámina T₀^(1/cos θ − 1) con T₀ de la transmisión normal, constante desde 80°) o `table` (tabla medida con `axes.table_angle_deg` y `grid`). Medir a 0°, 30° y 45° como mínimo; sin medida, `slab` es un supuesto. |
| `dosimetry.surface_factors.inherent_al_mm` | valor + estado + fuente | con `surface_factors` | mm Al | Aluminio efectivo de la familia de tablas. Debe coincidir con `tube.fixed_effective_al_mm` si ambos están. |
| `table.hardening.equivalent_al_mm` | valor + estado + fuente | con `table.hardening` | mm Al | Aluminio equivalente de tablero y colchoneta a incidencia normal. No se supone. |

`extra_v1` recoge opciones del formato interno que aún no tienen campo propio (la política del lanzador del Azurion, el paciente de las demostraciones sintéticas…) y las fusiona tal cual. Es lo que usa la migración para no perder nada.

## Qué comprueba `check` y qué no

- Comprueba que el perfil está completo y es coherente, que las tablas existen y no han sido modificadas y que el aluminio efectivo del tubo y el de las tablas espectrales coinciden.
- Con un perfil sin paciente propio no puede ejecutar el motor entero: eso ocurre al calcular un caso, que aporta el paciente, el registro y el RDSR.
- **No valida el equipo.** Un perfil con todos sus datos `assumed` es coherente y se puede usar para investigación, pero sus resultados descansan en supuestos. La caracterización de una sala es un trabajo de medida que el programa guía y registra, y no sustituye.
- La lectura de la colimación del RDSR usa hoy los conceptos de Philips. Para otros fabricantes la geometría y la dosimetría del perfil funcionan, pero hace falta añadir la lectura de su RDSR.
