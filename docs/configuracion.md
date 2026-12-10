# Configuración de DermaDose

## Qué archivo usar

Este documento describe la **configuración interna** que recibe el motor. Para una sala, lo normal es escribir un perfil en formato simplificado ([`equipos/`](../equipos), [guía](perfil_equipo.md)): el programa lo traduce a esta configuración y la guarda en `configuracion_efectiva.json`. Los perfiles en formato interno siguen funcionando; los de abajo, en `tests/data/equipos_internos/`, sirven de ejemplo y de prueba.

Copia **un solo JSON de equipo** a la carpeta del caso, junto al RDSR, el STL y el JSON homónimo de Slicer. El lanzador detecta el JSON de equipo por sus campos. El JSON de Slicer sigue siendo necesario para la malla.

| Perfil | Qué utiliza | Para qué sirve |
|---|---|---|
| [`factores_sinteticos.json`](../tests/data/equipos_internos/factores_sinteticos.json) | Geometría simulada y factores constantes de la demo original. BSF 1,25, conversión a piel 1,05, corrección de kerma 1 y transmisión normal de mesa 0,8. | Comprobar el flujo y comparar con una referencia ficticia. |
| [`benmakhlouf_tabulado.json`](../tests/data/equipos_internos/benmakhlouf_tabulado.json) | Tablas publicadas de Benmakhlouf para estimar dosis de entrada en agua. El perfil parte de tungsteno y 3,1 mm Al efectivos asumidos y exige campos cuadrados. Conserva geometría y correcciones de equipo simuladas. | Comparar los factores publicados con el modelo sintético o espectral. |
| [`azurion_benmakhlouf_spekpy.json`](../tests/data/equipos_internos/azurion_benmakhlouf_spekpy.json) | Perfil específico de investigación del Philips Azurion MRC 200 0407. Usa factores monoenergéticos de Benmakhlouf integrados con espectros de SpekPy según la ecuación 13. Usa 4,270081 mm Al equivalentes ajustados a 11° de ánodo. | Modelo más específico disponible para ese Azurion. La geometría y los factores de la instalación siguen siendo nominales o provisionales. |

Los dos primeros perfiles conservan una geometría de equipo ficticia. Una comparación que busque aislar el efecto del modelo dosimétrico requiere mantener la geometría y la colocación constantes. El tercer perfil consulta tablas precalculadas por evento, por lo que no necesita ejecutar SpekPy. El lanzador puede localizar las tablas incluidas en el paquete cuando se copia este perfil a una carpeta externa.

## Identificación y geometría

Para usar las dimensiones medidas del tablero de Hemodinámica 1 y completar la colocación TC → tablero → isocentro, consulta la [guía del registro geométrico del Azurion](registro_tc_azurion.md).

| Campo | Significado |
|---|---|
| `version` | Identificador de revisión del perfil. Permite reproducir el cálculo. |
| `manufacturer`, `model` | Fabricante y modelo de equipo que representa el perfil. |
| `validation_status` | Estado de caracterización o validación declarado. Los perfiles publicados son de investigación o simulación. |
| `dose_medium` | Medio de la dosis calculada, `water` o `skin` según el modelo. |
| `geometry.source_to_isocenter_mm`, `source_to_detector_mm`, `source_to_irp_mm` | Distancias de referencia desde el foco al isocentro, detector y punto de referencia intervencionista, respectivamente. Se leen de cada evento del RDSR; en el perfil son opcionales y solo se usan si un evento no las trae (si falta en ambos, el cálculo se detiene con un error que lo dice). |
| `geometry.field_reference` | Plano de referencia de las dimensiones del campo, detector o isocentro. |
| `geometry.primary_sign`, `secondary_sign` | Signos de los ángulos del arco en la convención interna. |
| `geometry.rotation_order` | Orden de aplicación de los giros primario y secundario. |
| `geometry.isocenter_mm` | Coordenadas internas del isocentro. Si se omite, se toma el origen. |
| `geometry.table_coordinates` | Sistema de posiciones de mesa esperado. `legacy` usa las coordenadas convencionales del equipo e `isocenter` las relativas al isocentro. |
| `geometry.table_origin_mm`, `table_matrix` | Origen de referencia de mesa y transformación de sus ejes al sistema interno. |
| `geometry.table_plane_z_mm` | Altura del plano de la mesa en el modelo de referencia. |
| `geometry.table_half_width_mm`, `table_half_length_mm` | Semianchura y semilongitud del tablero para detectar si un rayo lo atraviesa. |

## Superficie y factores de dosis

| Campo | Significado |
|---|---|
| `patient.type` | Tipo de superficie. Los perfiles sintéticos parten de un plano y el lanzador permite seleccionar una malla. |
| `patient.width_mm`, `length_mm`, `z_mm`, `normal` | Dimensiones, altura y normal del plano sintético. |
| `patient.thickness_mm`, `resolution_mm` | Espesor del modelo y resolución nominal del muestreo. |
| `patient.origin_on_table_mm` | Desplazamiento de la superficie respecto a la mesa. La malla puede tener además su propia transformación. |
| `factors.cf` | Factor de corrección del kerma registrado. |
| `geometry.collimation_shape` | Forma del campo colimado: `rectangular` (por defecto) o `circular`. Con `circular`, el campo es el círculo inscrito en el ancho y el alto del RDSR (una elipse si difieren) y su área es π/4·ancho·alto; si el RDSR solo da el área (113790), el diámetro es √(4·área/π). Un RDSR mejorado que incluya el contorno del campo (Radiation Field Outline, 130517, TID 10049) manda sobre el perfil: ELLIPSE es circular y un POLYGON de cuatro vértices, rectangular. La forma usada y su origen quedan en cada evento (`collimation_shape`, `collimation_shape_source`) y en `assumptions`. |
| `table_attenuation` | Modelo de transmisión de mesa de los perfiles de investigación (por defecto desde 0.9.0): fibra de carbono con atenuación dependiente de la calidad del haz, como el de Bayer/Radimetrics. T = exp(−μ(CHR)·ρ·t/cos θ) por rayo que atraviesa el tablero, con θ el ángulo con la normal del tablero (fijo desde 80°), ρ = 1,78 g/cm³ y μ/ρ del carbono de NIST a la energía efectiva de la primera CHR. La CHR de cada kV y Cu sale del conjunto de factores de superficie del perfil. Claves: `model` = `hvl_carbon_fibre`; `t0_reference` (transmisión a incidencia normal en `kvp_ref` y `cu_ref`) o `thickness_mm` (espesor equivalente de carbono); `al_with_cu_mm` (Al que el equipo añade con cada filtro de Cu: 1,0 en el Azurion); `provenance`. Al cargar se convierte en el factor `table_total` (tabla kV × mm Cu × ángulo) y la especificación queda en `_table_attenuation` con el espesor usado. Excluye `table_total`, `table_normal` y `table_angular`. El perfil genérico ancla T₀ = 0,80 a 70 kV y 0,4 mm Cu, valor nominal. El del Azurion (0.22.0) declara 4 mm de carbono más la colchoneta de 65 mm a 0,05 g/cm³ (T₀ = 0,77–0,84 según la calidad; 0,816 a 70 kV y 0,4 mm Cu). Sustitúyalos por la transmisión medida de tablero y colchoneta si se dispone de ella. |
| `factors.table_normal`, `table_angular` | Alternativa sin dependencia con la energía: transmisión normal constante por una corrección angular tabulada por rayo (`table_angle_deg`), por ejemplo la lámina T₀^(1/cos θ − 1) que usaban los perfiles hasta 0.8.2. |
| `factors.table_total` | Transmisión total por rayo tabulada a mano; sustituye a `table_normal` × `table_angular`. `python -m dermadose.haz.table_attenuation PERFIL SALIDA --t0-referencia 0.8 --al-con-cu-mm 1.0` escribe la misma tabla que `table_attenuation` en un perfil, para revisarla o editarla. |
| `factors.bsf`, `f_skin` | Retrodispersión y conversión a piel explícitas en la demo sintética. |
| `value`, `provenance`, `identifier`, `relative_standard_uncertainty` | Valor del factor, procedencia, identificador e incertidumbre estándar relativa. `null` indica que no se ha declarado la incertidumbre. |
| `tube_output.reference_distance_mm`, `yield_gy_per_mas` | Distancia y rendimiento de referencia, en Gy/mAs, para la estimación alternativa de kerma por rendimiento. |
| `rdsr_relative_standard_uncertainty` | Incertidumbre estándar relativa asignada al dato dosimétrico del RDSR. |
| `allow_uniform_sweep` | Permite aproximar un barrido angular con reparto uniforme cuando el cálculo lo admite. |

## Tablas y perfil Azurion

| Campo | Significado |
|---|---|
| `surface_factors.provider` | Selecciona tablas publicadas o derivadas. El [metadato del Azurion](../dermadose/data/derived_azurion_hvl/metadata.json) documenta su derivación con SpekPy y la ecuación 13 de Benmakhlouf. |
| `surface_factors.dataset_directory` | Carpeta de la tabla derivada y su metadato. La ruta relativa se interpreta desde el JSON de equipo. |
| `surface_factors.inherent_al_mm`, `target` | Filtración fija efectiva en mm Al equivalentes y material del blanco. En el perfil Azurion, el valor representa la filtración efectiva ajustada a la HVL medida. |
| `surface_factors.aluminium_policy` | Regla para combinar el aluminio fijo con el aluminio registrado por evento. |
| `surface_factors.aluminium_interpolation` | `none` (por defecto) o `linear_between_families`. Con la segunda, un aluminio total entre dos familias tabuladas se interpola linealmente; fuera del intervalo tabulado se sigue deteniendo el cálculo. La auditoría registra las familias y los pesos. |
| `surface_factors.expected_anode_angle_deg` | Ángulo de ánodo exigido para la tabla seleccionada. |
| `surface_factors.field_shape_policy`, `out_of_domain` | Regla para representar la forma del campo y comportamiento si los parámetros quedan fuera del dominio tabulado. `equal_area` usa un cuadrado de área equivalente. |
| `surface_factors.incident_kerma_basis`, `quality_basis` | Definición del kerma incidente y aproximación de calidad de haz usada para consultar la tabla. |
| `surface_factors.provenance`, `allow_water_phantom_approximation` | Origen e hipótesis del modelo y permiso explícito para usar la aproximación de fantoma de agua. |
| `scatter_kernel` | `true`, `false` u objeto `{enabled, shape, margin_mm, grid_mm, length_cm}`. Con él, la dosis es k_f·(P + S): la retrodispersión S sale de convolucionar el primario con un núcleo exp(−r/λ)/r cuya λ se ajusta a la curva k_BS(lado) de las tablas activas y cuya amplitud reproduce su k_BS en el centro del campo. Solo afecta a `skin_dose`. Ver [Retrodispersión fuera del campo](dispersion_fuera_campo.md). |
| `research_policy` | Política de investigación, genérica para cualquier equipo. Hasta 0.11 se llamaba `azurion_profile` (con `name`); ese nombre se sigue leyendo, pero no ambos a la vez. |
| `research_policy.tube_model` | Tubo con validaciones propias (hoy, `MRC 200 0407`). |
| `research_policy.allow_research_assumptions` | Permite las hipótesis de investigación: recuperar SID, SOD o SRP de eventos vecinos que coinciden y estimar eslabones de colocación. |
| `research_policy.fixed_filtration_characterized`, `geometry_characterized`, `calibration_characterized` | Declaran si se han caracterizado la filtración fija, la geometría y la calibración del equipo. |
| `research_policy.reference_table_from_first_event` | Solo para el modelo sintético sin registro TC: usa la posición de mesa del primer evento como origen. Con malla registrada, la referencia de sala se mide o se estima según [Sistemas de referencia](sistemas_de_referencia.md). |
| `table_calibration.reference.origin_isocenter_mm`, `status`, `estimate` | Referencia de sala estimada: posición de O_T en I para las lecturas `readings_long_lat_height_mm`, con método e hipótesis. La escribe el lanzador si falta el marcador. |
| `table_calibration.motion_matrix_i_per_mm`, `motion_matrix_status` | Matriz S (columnas: lecturas longitudinal, lateral y altura). `null` marca una lectura sin caracterizar. |
| `tube_characterization.model`, `fixed_effective_al_mm`, `filtration_basis` | Identidad del tubo, aluminio fijo efectivo y base de ese valor. Deben ser coherentes con la tabla espectral seleccionada. |

Mantén los parámetros de sala en el perfil de equipo y la transformación específica del paciente en los datos del caso. Antes de interpretar la colocación como representativa de una intervención, comprueba con un fantoma la lateralidad, los signos angulares y los desplazamientos de mesa.

### Ajuste de la calidad del haz del Azurion

En «Calibración Radimetrics» de Caracterizacion_Azurion, la serie None a 40, 60, 80, 100 y 120 kV dio 1,71, 2,83, 3,76, 4,70 y 5,45 mm Al. Con SpekPy 2.5.4, blanco W, ánodo de 11°, coeficientes NIST e intervalos de 0,5 keV, se minimizó la media del cuadrado del error relativo de la primera HVL sobre esos cinco puntos. El RDSR aporta los espesores adicionales de Al y Cu de cada evento. Las series con 1 mm Al y 0,1, 0,4 o 0,9 mm Cu se reservaron para comprobación. La lectura de 1,62 mm Al a 40 kV con 0,4 mm Cu queda pendiente de verificar. La validación experimental de la PSD sigue pendiente.

### Trazado de la primera entrada

Por defecto, la primera entrada sobre mallas se calcula con una proyección central desde el foco, vectorizada en NumPy (`numpy_central_projection_cpu` en `resultados.json`). Exige una superficie cerrada y orientada hacia fuera, que el cargador de mallas ya comprueba. Si alguna cara orientada al foco alcanza el plano del foco, el cálculo pasa automáticamente al trazador de referencia de Trimesh (o VTK con mallas de 200 000 caras o más si hay PythonSlicer). Para forzar el trazador de referencia, define la variable de entorno `DERMADOSE_RAY_BACKEND=trimesh` antes de ejecutar.
