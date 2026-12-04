# Perfil de equipo (formato simplificado)

Un fichero JSON por angiógrafo, con siete bloques. Ningún campo es obligatorio:
lo que falte se toma del perfil del que hereda (`extends`) y, en último término,
del perfil genérico sintético (`skindose_verifier/data/perfil_generico.json`).
Los resultados avisan de cada dato supuesto.

Un valor se puede escribir tal cual (`810`) o con su origen
(`{"value": 810, "source": "manual del equipo"}`). Sin `source`, el programa lo
trata como supuesto y lo lista en `configuration_warnings`.

Ejemplo completo: `config/perfil_azurion_hemodinamica_1.json`.

| Bloque | Campo | Qué es | Si falta |
|---|---|---|---|
| `device` | `name`, `manufacturer`, `model`, `notes` | Identificación; el cálculo no depende de la marca. | Equipo genérico |
| `geometry` | `source_to_isocenter_mm` | Distancia foco–isocentro (respaldo de DCM 113748). | 750 |
| | `reference_point_from_isocenter_mm` | Punto de referencia de Ka,r medido desde el isocentro hacia el foco. | 150 (IEC 60601-2-43) |
| | `field_size_at` | `detector` o `isocenter`: dónde da el RDSR el tamaño del campo. | `detector` |
| | `collimation` | `rectangular` o `circular`. | `rectangular` |
| | `angle_signs` | `[±1, ±1]`: signo de los ángulos primario y secundario frente al convenio DICOM (+1: detector a la izquierda del paciente y hacia la cabecera). | `[1, 1]` |
| | `source_to_detector_mm` | Respaldo si el RDSR no da DCM 113750. | 1200 |
| `beam` | `anode_angle_deg` | Ángulo del ánodo. | 12 |
| | `fixed_filtration_mm_al` | Filtración fija total. | 2,5 |
| | `al_with_cu_filter_mm` | Al que el equipo añade con cada filtro de Cu. | 0 |
| | `hvl_measured` | Lista de `{kvp, cu_mm, hvl_mm_al}`. Se comparan con las tablas usadas; una diferencia mayor del 5 % da un aviso. | — |
| | `spectral_dataset` | Carpeta de tablas espectrales propias (`python -m skindose_verifier.spectral`). | Se busca una del paquete con el mismo ánodo y Al |
| `calibration` | `cf` | Número, o lista `[{kvp, cf}]`. | 1,0 |
| `table` | `size_mm` | Largo, ancho y espesor del tablero. | `[2500, 500, 30]` |
| | `readings_to_motion` | Matriz 3 × 3; columnas: lecturas longitudinal, lateral y altura (DCM 113751–113753). | Identidad |
| | `reference` | `{isocenter_on_table_mm, readings_mm}`: el isocentro en el tablero para unas lecturas. | Se estima (técnica isocéntrica) |
| | `transmission` | `{t0, kvp, cu_mm}`: transmisión de mesa y colchoneta a incidencia normal; el programa calcula kV, Cu y ángulo. | 0,80 a 70 kV y 0,4 mm Cu |
| | `mattress_mm` | `{free, loaded}`: colchoneta libre y bajo carga. | 50 y 30 |
| `patient` | `posture` | `supine_head_first`, `supine_feet_first`, `prone_head_first`, `prone_feet_first`; solo si el RDSR no la da. | `supine_head_first` |
| | `shoulders_from_head_edge_mm` | Borde de cabecera a hombros, sin registro de la TC. | 400 |
| `dosimetry` | `medium` | `water` (por ahora el único). | `water` |
| | `surface_factors` | `spectral` o `benmakhlouf_2011`. | `benmakhlouf_2011` |

Comprobar un perfil y ver la configuración interna que genera:

```
python -m skindose_verifier.profile config/perfil_azurion_hemodinamica_1.json [--interno]
```

Al cargarse, el perfil se traduce a la configuración interna (la de
`docs/configuracion.md`), que se guarda en `configuracion_efectiva.json`. Los
perfiles en formato interno siguen funcionando.
