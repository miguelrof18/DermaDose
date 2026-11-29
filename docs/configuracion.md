# Configuración de DermaDose

## Qué archivo usar

Los perfiles tienen dos formatos. El formato nuevo, [perfil de equipo](perfil_de_equipo.md), agrupa los datos por secciones y registra el valor, el estado (medido, fabricante, literatura o supuesto) y la fuente de cada dato de caracterización; es el que conviene para adaptar el programa a otro equipo. El formato anterior, descrito en esta página, sigue funcionando y es el que usa el motor internamente.

Los perfiles reutilizables están en [`config/`](../config). Copia **un solo JSON de equipo** a la carpeta del caso, junto al RDSR, el STL y el JSON homónimo de Slicer. El lanzador detecta el JSON de equipo por sus campos. El JSON de Slicer sigue siendo necesario para la malla.

| Perfil | Qué utiliza | Para qué sirve |
|---|---|---|
| [`factores_sinteticos.json`](../config/factores_sinteticos.json) | Geometría simulada y factores constantes de la demo original. BSF 1,25, conversión a piel 1,05, corrección de kerma 1 y transmisión normal de mesa 0,8. | Comprobar el flujo y comparar con una referencia ficticia. |
| [`benmakhlouf_tabulado.json`](../config/benmakhlouf_tabulado.json) | Tablas publicadas de Benmakhlouf para estimar dosis de entrada en agua. El perfil parte de tungsteno y 3,1 mm Al efectivos asumidos y exige campos cuadrados. Conserva geometría y correcciones de equipo simuladas. | Comparar los factores publicados con el modelo sintético o espectral. |
| [`azurion_benmakhlouf_spekpy.json`](../config/azurion_benmakhlouf_spekpy.json) | Perfil específico de investigación del Philips Azurion MRC 200 0407. Usa factores monoenergéticos de Benmakhlouf integrados con espectros de SpekPy según la ecuación 13. Usa 4,270081 mm Al equivalentes ajustados a 11° de ánodo. | Modelo más específico disponible para ese Azurion. La geometría y los factores de la instalación siguen siendo nominales o provisionales. |

Los dos primeros perfiles conservan una geometría de equipo ficticia. Una comparación que busque aislar el efecto del modelo dosimétrico requiere mantener la geometría y la colocación constantes. El tercer perfil consulta tablas precalculadas por evento, por lo que no necesita ejecutar SpekPy. El lanzador puede localizar las tablas incluidas en el paquete cuando se copia este perfil a una carpeta externa.

## Identificación y geometría

Para usar las dimensiones medidas del tablero de Hemodinámica 1 y completar la colocación TC → tablero → isocentro, consulta la [guía del registro geométrico del Azurion](registro_tc_azurion.md).

| Campo | Significado |
|---|---|
| `version` | Identificador de revisión del perfil. Permite reproducir el cálculo. |
| `manufacturer`, `model` | Fabricante y modelo de equipo que representa el perfil. |
| `validation_status` | Estado de caracterización o validación declarado. Los perfiles publicados son de investigación o simulación. |
| `dose_medium` | Medio de la dosis calculada, `water` o `skin` según el modelo. |
| `geometry.source_to_isocenter_mm`, `source_to_detector_mm`, `source_to_irp_mm` | Distancias de referencia desde el foco al isocentro, detector y punto de referencia intervencionista, respectivamente. La geometría efectiva por evento se obtiene del RDSR según las reglas del perfil. |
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
| `factors.table_normal`, `table_angular` | Transmisión normal de mesa y corrección angular configurada, aplicables a rayos que atraviesan el tablero. `table_angular` se evalúa por rayo con `table_angle_deg`, el ángulo respecto a la normal del tablero. Los perfiles de investigación usan la tabla de lámina T₀^(1/cos θ − 1) con el mismo T₀ que `table_normal` (identificador `SLAB-T0.80`, constante desde 80°). Si se cambia T₀, hay que regenerar la tabla con el mismo valor. |
| `factors.bsf`, `f_skin` | Retrodispersión y conversión a piel explícitas en la demo sintética. |
| `value`, `provenance`, `identifier`, `relative_standard_uncertainty` | Valor del factor, procedencia, identificador e incertidumbre estándar relativa. `null` indica que no se ha declarado la incertidumbre. |
| `tube_output.reference_distance_mm`, `yield_gy_per_mas` | Distancia y rendimiento de referencia, en Gy/mAs, para la estimación alternativa de kerma por rendimiento. |
| `rdsr_relative_standard_uncertainty` | Incertidumbre estándar relativa asignada al dato dosimétrico del RDSR. |
| `allow_uniform_sweep` | Permite aproximar un barrido angular con reparto uniforme cuando el cálculo lo admite. |

## Efecto talón calculado (opcional)

Sin el bloque `tube_heel` el perfil del haz es uniforme, como hasta ahora. Con él, el motor multiplica la dosis de cada celda por un perfil relativo de kerma P calculado con espectros de SpekPy fuera de eje, normalizado al rayo central. No es un perfil medido ni un ajuste a medidas de dosis.

```json
"tube_heel": {
  "table": "talon_azurion.json",
  "anode_cathode_axis": "field_y",
  "cathode_sign": 1,
  "orientation_source": "dónde consta la orientación del tubo (manual del fabricante, marca del tubo…)"
}
```

| Campo | Significado |
|---|---|
| `table` | Tabla generada con `python -m skindose_verifier.heel build`. Lleva suma de comprobación y el motor la rechaza si se modifica. |
| `anode_cathode_axis` | Eje del detector paralelo al eje ánodo-cátodo: `field_x` (el del ancho de campo) o `field_y` (el de la altura). |
| `cathode_sign` | `1` si el sentido positivo de ese eje apunta hacia el cátodo, `-1` si apunta hacia el ánodo. |
| `orientation_source` | Procedencia de los dos campos anteriores. |

**La orientación del tubo no se supone.** Si falta cualquiera de los tres campos de orientación, el perfil no se carga. Un eje o un signo equivocados invierten el gradiente, así que el dato debe salir de la documentación del equipo.

Generación de la tabla (una vez por tubo, necesita SpekPy 2.5.4 y puede tardar):

```
python -m skindose_verifier.heel build --out talon_azurion.json --kvps 50,60,70,80,90,100,110,120 --cu 0,0.1,0.2,0.3,0.4,0.6,0.9 --tan-ac -0.3,-0.2,-0.1,0,0.1,0.2,0.3 --tan-t 0,0.1,0.2,0.3 --al 4.270081 --anode-angle 11
python -m skindose_verifier.heel report talon_azurion.json --kvp 80 --cu 0.1
```

- `--tan-ac` y `--tan-t` son tangentes del ángulo respecto al rayo central, en el eje ánodo-cátodo y en el transversal. Deben cubrir el campo mayor sobre la distancia de referencia: tan = semicampo/distancia (un semicampo de 15 cm a 100 cm da 0,15). Fuera del rango calculado el motor da un error y no extrapola.
- `--al` y `--anode-angle` deben ser los del tubo del equipo. La tabla es válida solo para esos valores.
- `report` imprime P en el eje, a ambos lados del eje ánodo-cátodo y a través de él. Compruebe que P(eje) = 1 y que el lado del cátodo es mayor que el del ánodo, y que el cociente es del orden de lo publicado para su tubo.

Qué contiene y qué no: P incluye la anisotropía de emisión, la autofiltración del ánodo y el mayor camino por los filtros planos fuera de eje, tal como los modela SpekPy. El motor ya aplica el inverso del cuadrado con la distancia real, por lo que P se define sin esa parte geométrica: P = K(x,y,z)·(r/z)²/K(0,0,z). Se supone que el kerma fuera de eje de SpekPy sigue 1/r², que es lo que describe su documentación; `report` permite comprobarlo. No se propaga el endurecimiento fuera de eje a la retrodispersión, a f ni a la transmisión de mesa. Un único eje del tubo vale para todos los planos del equipo. `tube_heel` excluye `factors.beam_profile`: son dos descripciones del mismo efecto y se rechaza la configuración si coinciden. El informe de incertidumbre añade la incertidumbre del talón a los componentes no cuantificados.

## Endurecimiento del haz por la mesa (opcional)

Los factores de superficie B y f se consultan con la calidad del haz a la salida del tubo (kV, Al, Cu del evento). Un rayo que atraviesa la mesa y la colchoneta llega más duro. Sin el bloque `table_hardening` no se corrige, como hasta ahora. Con él, el motor multiplica B·f de las celdas bajo la mesa por el cociente

R = C(espectro tras la filtración base + t/cos θ de Al) / C(espectro tras la filtración base), con C = ⟨B·f⟩_K,

calculado con el mismo método espectral que las tablas derivadas (Eq. 13 de Benmakhlouf con espectros de SpekPy). Numerador y denominador salen del mismo método, así que su sesgo absoluto se cancela.

```json
"table_hardening": {
  "table": "endurecimiento_azurion.json",
  "equivalent_al_mm": 1.0,
  "equivalent_al_source": "dónde consta el aluminio equivalente de la mesa y la colchoneta"
}
```

| Campo | Significado |
|---|---|
| `table` | Tabla generada con `python -m skindose_verifier.hardening`. Lleva suma de comprobación y se rechaza si se modifica. |
| `equivalent_al_mm` | Aluminio equivalente de tablero y colchoneta a incidencia normal. **No se supone**: debe declararse con su procedencia. Se aplica como lámina plana, t/cos θ, con θ el ángulo respecto a la normal del tablero (igual que `table_angular`), con tope a 80°. |
| `equivalent_al_source` | Procedencia del valor anterior. |

Requisitos y comprobaciones:

- Requiere `surface_factors` (proveedor espectral). Con `bsf`/`f_skin` explícitos no hay espectro que endurecer y la configuración se rechaza.
- Solo actúa en la etapa `skin_dose`.
- Si `surface_factors.expected_anode_angle_deg` está declarado, debe coincidir con el ángulo de la tabla. Si no está declarado, la configuración lo avisa en `configuration_warnings`.
- No extrapola: la tabla debe cubrir kV, Cu, Al base, lado de campo y el Al extra máximo t/cos 80° (con t = 1 mm, unos 5,8 mm). Fuera del rango hay un error con ese dato.

Por qué no se añade la mesa como aluminio extra en las tablas: las familias de Al del dataset del Azurion van de 4,270081 a 5,370081 mm. Con la base en 4,27 mm quedan 1,1 mm de margen a incidencia normal, que los eventos con Al añadido ya consumen en parte, y con 1 mm de equivalente de mesa se sale del rango hacia los 25° de oblicuidad.

```
python -m skindose_verifier.hardening --out endurecimiento_azurion.json --kvps 40,50,60,70,80,90,100,110,125 --cu 0,0.1,0.2,0.3,0.4,0.6,0.9 --sides 5,10,20,25,35 --base-al 4.270081,4.370081,5.270081,5.370081 --extra-al 0,0.5,1,1.5,2,3,4,6,8 --anode-angle 11
```

Qué hace y qué no:

- Corrige solo B·f. La transmisión T sigue siendo la configurada: no se deriva del espectro. El informe recoge en `component_ranges` el cociente aplicado (`table_hardening_bf`) y la transmisión que implican los mismos espectros (`table_transmission_implied_by_spectrum`), para compararla con `table_normal`/`table_angular`. Si difieren mucho, `equivalent_al_mm` y T no describen la misma mesa.
- **Posible doble conteo con T₀ ajustado.** Si T se obtuvo dividiendo una dosis medida entre la calculada sin endurecimiento, el valor ya absorbe parte de este efecto. Con `table_hardening` activo conviene reajustar T.
- La equivalencia en aluminio la declara el fabricante a una calidad concreta y es aproximada en otras.
- El informe añade la incertidumbre de este término a los componentes no cuantificados.

## Tablas y perfil Azurion

| Campo | Significado |
|---|---|
| `surface_factors.provider` | Selecciona tablas publicadas o derivadas. El [metadato del Azurion](../skindose_verifier/data/derived_azurion_hvl/metadata.json) documenta su derivación con SpekPy y la ecuación 13 de Benmakhlouf. |
| `surface_factors.dataset_directory` | Carpeta de la tabla derivada y su metadato. La ruta relativa se interpreta desde el JSON de equipo. |
| `surface_factors.inherent_al_mm`, `target` | Filtración fija efectiva en mm Al equivalentes y material del blanco. En el perfil Azurion, el valor representa la filtración efectiva ajustada a la HVL medida. |
| `surface_factors.aluminium_policy` | Regla para combinar el aluminio fijo con el aluminio registrado por evento. |
| `surface_factors.aluminium_interpolation` | `none` (por defecto) o `linear_between_families`. Con la segunda, un aluminio total entre dos familias tabuladas se interpola linealmente; fuera del intervalo tabulado se sigue deteniendo el cálculo. La auditoría registra las familias y los pesos. |
| `surface_factors.expected_anode_angle_deg` | Ángulo de ánodo exigido para la tabla seleccionada. |
| `surface_factors.field_shape_policy`, `out_of_domain` | Regla para representar la forma del campo y comportamiento si los parámetros quedan fuera del dominio tabulado. `equal_area` usa un cuadrado de área equivalente. |
| `surface_factors.incident_kerma_basis`, `quality_basis` | Definición del kerma incidente y aproximación de calidad de haz usada para consultar la tabla. |
| `surface_factors.provenance`, `allow_water_phantom_approximation` | Origen e hipótesis del modelo y permiso explícito para usar la aproximación de fantoma de agua. |
| `azurion_profile.name`, `tube_model` | Identifican las reglas Philips y el conjunto de tubo asociado. |
| `azurion_profile.allow_research_assumptions` | Permite las hipótesis del perfil de investigación. |
| `azurion_profile.fixed_filtration_characterized`, `geometry_characterized`, `calibration_characterized` | Declaran si se han caracterizado la filtración fija, la geometría y la calibración del equipo. |
| `azurion_profile.reference_table_from_first_event` | Solo para el modelo sintético sin registro TC: usa la posición de mesa del primer evento como origen. Con malla registrada, la referencia de sala se mide o se estima según [Sistemas de referencia](sistemas_de_referencia.md). |
| `table_calibration.reference.origin_isocenter_mm`, `status`, `estimate` | Referencia de sala estimada: posición de O_T en I para las lecturas `readings_long_lat_height_mm`, con método e hipótesis. La escribe el lanzador si falta el marcador. |
| `table_calibration.motion_matrix_i_per_mm`, `motion_matrix_status` | Matriz S (columnas: lecturas longitudinal, lateral y altura). `null` marca una lectura sin caracterizar. |
| `tube_characterization.model`, `fixed_effective_al_mm`, `filtration_basis` | Identidad del tubo, aluminio fijo efectivo y base de ese valor. Deben ser coherentes con la tabla espectral seleccionada. |

Mantén los parámetros de sala en el perfil de equipo y la transformación específica del paciente en los datos del caso. Antes de interpretar la colocación como representativa de una intervención, comprueba con un fantoma la lateralidad, los signos angulares y los desplazamientos de mesa.

### Ajuste de la calidad del haz del Azurion

En «Calibración Radimetrics» de Caracterizacion_Azurion, la serie None a 40, 60, 80, 100 y 120 kV dio 1,71, 2,83, 3,76, 4,70 y 5,45 mm Al. Con SpekPy 2.5.4, blanco W, ánodo de 11°, coeficientes NIST e intervalos de 0,5 keV, se minimizó la media del cuadrado del error relativo de la primera HVL sobre esos cinco puntos. El RDSR aporta los espesores adicionales de Al y Cu de cada evento. Las series con 1 mm Al y 0,1, 0,4 o 0,9 mm Cu se reservaron para comprobación. La lectura de 1,62 mm Al a 40 kV con 0,4 mm Cu queda pendiente de verificar. La validación experimental de la PSD sigue pendiente.

### Trazado de la primera entrada

Por defecto, la primera entrada sobre mallas se calcula con una proyección central desde el foco, vectorizada en NumPy (`numpy_central_projection_cpu` en `resultados.json`). Exige una superficie cerrada y orientada hacia fuera, que el cargador de mallas ya comprueba. Si alguna cara orientada al foco alcanza el plano del foco, el cálculo pasa automáticamente al trazador de referencia de Trimesh (o VTK con mallas de 200 000 caras o más si hay PythonSlicer). Para forzar el trazador de referencia, define la variable de entorno `DERMADOSE_RAY_BACKEND=trimesh` antes de ejecutar.
