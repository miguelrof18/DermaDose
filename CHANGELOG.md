# Cambios

## 0.11.1 · diciembre de 2026

### El RDSR es la única entrada

- Sexo, edad, altura y peso para elegir el maniquí de la familia se leen solo de la cabecera del RDSR. Se retiran `--sexo`, `--edad-anios`, `--estatura-cm`, `--peso-kg` y `--diametro-cm` del lanzador y el parámetro `patient` de `prepare_example`; `patient_from_rdsr` ya no admite valores que sustituyan a los del RDSR.
- Si falta un dato se aplica la regla de respaldo: sin edad, maniquí adulto; sin sexo, masculino; sin altura o sin peso, el maniquí de referencia del grupo sin escalar.
- Cada caso anota de dónde sale cada dato (`phantom_selection.patient_data`, `patient_data_source` y `fallbacks`): en `seleccion_entrada.json`, en las hipótesis de la colocación, en pantalla y en el resumen del lote.
- El texto del procedimiento (para la posición de los brazos) incluye también el código de procedimiento de la cabecera (Procedure Code Sequence, 0008,1032). El «procedimiento informado» del contenido del RDSR (DCM 121058) no sirve: solo dice «Projection X-Ray».
- `batch_runner` calcula por defecto sobre el maniquí de la familia (`--malla fantoma`) y su resumen incluye el maniquí y la fuente de los datos.

## 0.11.0 · diciembre de 2026

### Maniquí elegido según el paciente (método de Radimetrics)

- Nuevo `skindose_verifier/phantoms.py` y opción `--mesh fantoma` del lanzador (opción 3 en el modo interactivo): sin TC del paciente, se elige un maniquí de una biblioteca por grupo de edad y sexo y se escala en 3D a la estatura del paciente, eligiendo el de masa escalada más próxima al peso (o de diámetro efectivo escalado si no hay peso; el de referencia del grupo si faltan datos). Brazos abajo por defecto y arriba en protocolos de tórax, abdomen y pelvis. Reglas del documento de Bayer G.COM.RI.11.2016.0811; descripción en `docs/fantomas.md`.
- El RDSR aporta sexo, edad, estatura, peso y descripción del estudio de su cabecera DICOM (`RDSRData.patient`); `--sexo`, `--edad-anios`, `--estatura-cm`, `--peso-kg` y `--diametro-cm` los sustituyen.
- Biblioteca en `skindose_verifier/data/fantomas/biblioteca.json`; incluye solo el XCAT adulto masculino. `--biblioteca-fantomas` admite una biblioteca propia con más mallas.
- El maniquí escalado y su elección se guardan en `CARPETA/fantoma/` y en `placement_chain`.

## 0.10.0 · diciembre de 2026

### Perfil de equipo en formato simplificado

- Nuevo formato de perfil, independiente del fabricante: siete bloques (`device`, `geometry`, `beam`, `calibration`, `table`, `patient`, `dosimetry`) y 22 campos, todos opcionales. Lo que falta se hereda (`extends`) del perfil genérico sintético `skindose_verifier/data/perfil_generico.json`. Descripción en `docs/perfil_equipo.md`.
- Un valor puede llevar su origen (`{"value": …, "source": …}`); los que no lo llevan se avisan como supuestos en `configuration_warnings`. El estado del perfil queda en `validation_status`.
- Las CHR medidas (`beam.hvl_measured`) se comparan con las tablas espectrales o de Benmakhlouf usadas; una diferencia mayor del 5 % da un aviso.
- El perfil reúne en un fichero lo que antes estaba en el perfil del equipo y en el de la mesa: dimensiones, matriz de lecturas, referencia, transmisión y colchoneta (incluido el espesor bajo carga, que el lanzador usa en lugar del 60 % del libre).
- `patient.posture` se usa cuando el RDSR no informa de la postura.
- `config/perfil_azurion_hemodinamica_1.json`: el Azurion de Hemodinámica 1 en el nuevo formato. Da exactamente el mismo mapa que el perfil interno en el caso de demostración; sus 16 CHR medidas quedan dentro del 3,1 % de las tablas espectrales.
- `python -m skindose_verifier.profile PERFIL` comprueba un perfil y muestra la configuración interna. `Equipment.from_dict`, `Equipment.load` y el lanzador aceptan ambos formatos; el bloque interno `azurion_profile` admite `name = generic`.

## 0.9.1 · diciembre de 2026

### Forma de la colimación

- Nuevo `geometry.collimation_shape` en el perfil: `rectangular` (por defecto, como hasta ahora) o `circular`. Con `circular`, un punto está en el campo si cae dentro de la elipse inscrita en el ancho y el alto declarados (un círculo si son iguales), y el área del campo, que interviene en la elección de B y f y en la comprobación KAP/Ka,r, es π/4·ancho·alto.
- Si el RDSR solo da el área del campo (113790) y la colimación es circular, el diámetro se toma de esa área, √(4·área/π), en lugar del lado del cuadrado equivalente.
- El RDSR tradicional (TID 10003) no informa de la forma. Si el RDSR es mejorado y trae el contorno del campo (Radiation Field Outline, 130517, TID 10049), ese contorno manda: ELLIPSE es circular y un POLYGON de cuatro vértices, rectangular.
- Cada evento registra la forma usada y su origen (`collimation_shape`, `collimation_shape_source`); `assumptions` dice si la forma es supuesta, del perfil o del RDSR. Los perfiles del Azurion declaran `rectangular`.

## 0.9.0 · diciembre de 2026

### Transmisión de mesa dependiente de la calidad del haz (modelo de Bayer/Radimetrics)

- Los perfiles de investigación (`config/azurion_benmakhlouf_spekpy.json`, `config/benmakhlouf_tabulado.json`, `examples/equipo_benmakhlouf_investigacion.json` y `examples/ejemplo/equipo_azurion.json`) pasan de T₀ = 0,80 constante con corrección de lámina a `table_attenuation`: T = exp(−μ(CHR)·ρ·t/cos θ), el modelo del white paper de Radimetrics, con ρ = 1,78 g/cm³ y μ/ρ del carbono de NIST XCOM a la energía efectiva de la primera CHR. La CHR de cada kV y Cu sale del conjunto de factores de superficie del perfil (espectros SpekPy o tabla 3 de Benmakhlouf 2011).
- El espesor equivalente de carbono se fija con una transmisión de referencia: T = 0,80 a 70 kV y 0,4 mm Cu a incidencia normal, el mismo valor nominal de antes. La transmisión va de unos 0,79 a 0,81 en las calidades de un procedimiento típico; la ley angular es la misma (T₀^(1/cos θ)).
- Motivo: la transmisión de las mesas de fibra de carbono sube con el kV y el Cu (DeLorenzo et al. 2018 miden un 6 % entre 60 y 120 kV) y la T₀ constante no lo recoge. En los 27 casos de verificación de RFM 2024, con validación cruzada, la RMS baja de 4,65 % a 4,14 % (un parámetro por mesa).
- `table_attenuation` se expande al cargar en el factor `table_total`; la especificación y el espesor usado quedan en `_table_attenuation` de `configuracion_efectiva.json`. `table_normal` + `table_angular` siguen disponibles como alternativa.
- Los errores de la transmisión de mesa (por ejemplo, un kV fuera de la tabla de CHR) nombran el evento.
- Nuevo `skindose_verifier/table_attenuation.py`; `python -m skindose_verifier.table_attenuation PERFIL SALIDA` escribe la tabla en un perfil. `--al-con-cu-mm` (1,0 en el Azurion) solo se suma a los haces con Cu.
- Efecto en el caso de demostración del Azurion: PSD +0,6 % (465,3 → 467,9 mGy).

## 0.8.2 · diciembre de 2026

### Apoyo de la espalda sobre la colchoneta

- El registro TC–tablero con anclaje coloca un punto de la espalda a `a_T = (l, −e, −d)`, pero el paciente apoya por la parte más posterior del tronco, que no tiene por qué ser el anclaje. Tras la colocación se mide cuánto queda la superficie por debajo (o por encima) de la cara superior de la colchoneta y, si pasa de 5 mm, la malla se desplaza en vertical hasta que la espalda apoya en ella. Se ignora el 1 cm² más profundo (caras aisladas o bordes del TC); un desplazamiento de más de 150 mm detiene el cálculo, porque indica un registro erróneo.
- El desplazamiento forma parte de `M_T←C`, queda en `registro.support_adjustment` y en `placement_chain.support_adjustment` (profundidad, área por debajo de la colchoneta y del tablero, punto de apoyo en el TC) y se avisa en la consola, en `assumptions` y en `RESUMEN.md`.
- Se aplica a toda colocación con anclaje: registro de DermaDose Surface, XCAT y colocación estimada. `--sin-ajuste-apoyo` en el lanzador, o `patient.support_adjustment = false` en la configuración, reproduce los cálculos anteriores.
- Motivo: en un caso real con el anclaje marcado unos 30 mm dentro de la piel, la espalda quedaba hasta 41 mm por debajo de la colchoneta y la PSD puntual se sobrestimaba un 12 %.

### PSD media en 1 cm²

- La vecindad de 1 cm² pasa a ser un disco euclídeo conexo: las caras con el centroide a menos de √(A/π) del centro, unidas entre sí por caras del disco. Antes era un radio geodésico medido saltando entre centroides vecinos, que sobrestima la distancia; en mallas finas el disco reunía unos 67 mm², quedaba fuera de la banda 85–125 mm² y se descartaba justo en la zona de máxima dosis (en el caso real, 377 mGy en otra región frente a 515 mGy correctos).
- La búsqueda empieza por los discos que contienen caras con al menos la mitad del máximo, con cota superior exacta, y ya no necesita el grafo completo de caras: `max_neighbourhood_faces` pasa a 0 (sin límite) por defecto y la PSD en 1 cm² se calcula también en mallas de cientos de miles de caras.
- Ante empates se prefiere el disco con área más próxima a 1 cm², lejos de los bordes de la malla. `RESUMEN.md` muestra la PSD en 1 cm².

### Referencia de mesa medida en el Azurion de Hemodinámica 1

- Los perfiles del Azurion (`config/mesa_azurion_hemodinamica_1.json`, `config/azurion_benmakhlouf_spekpy.json` y `examples/ejemplo/equipo_azurion.json`) llevan la referencia tablero–isocentro medida con la calibración de regla de Radimetrics: isocentro a 202,5 mm de la cabecera con la lectura lateral en 694, a 17,5 mm del borde derecho del paciente con la longitudinal en 88 y a 155 mm sobre el tablero con la altura en 887. El lanzador ya no estima `t_0` ni `m_0` en esta sala; la colocación pasa de `estimated_target_at_isocenter` a `measured_marker`.
- Con la referencia medida, la altura del mapa en el paciente depende del registro TC–tablero: la distancia cabecera–hombros y el anclaje marcado en la piel de la espalda deben corresponder al paciente.

### Ejemplo, referencia de mesa y anclaje

- El evento de referencia de la mesa pasa a ser `kerma_weighted`: el evento más cercano a la mediana de las lecturas de mesa ponderada por Ka,r, es decir, la posición de trabajo. Antes era el primer evento. `--evento-referencia first|max_kerma|N` sigue disponible.
- Errores claros cuando:
  - el perfil Azurion es anterior a 0.7.0;
  - el anclaje de hombros no es coherente con la malla;
  - la distancia hombros–cabecera es menor de 150 mm (por ejemplo, 40 escrito en cm); en este caso también se rechaza al exportar desde DermaDose Surface.
- El visor 3D distingue el punto diana del anclaje del registro.

### Isodosis visibles sobre la malla

- `mapa_3d.png` con malla: vistas ortogonales posterior, anterior y laterales con oclusión real (z-buffer) e isodosis del 25, 50 y 75 % del máximo. Antes, con más de 200 000 caras, era una nube de puntos muestreados sin oclusión y la piel anterior tapaba los campos de la espalda.
- Visor interactivo: las curvas de isodosis se separan de la piel 1–2 mm a lo largo de la normal, para que la superficie no las tape a trozos. Cada curva lleva además un contorno de contraste para leerse sobre toda la paleta.
- Solo cambia la representación: la dosis calculada es la misma.

## 0.8.1 · noviembre de 2026

### Corrección angular de la transmisión de mesa

- Perfiles `azurion_benmakhlouf_spekpy`, `ejemplo/equipo_azurion`, `benmakhlouf_tabulado` y `equipo_benmakhlouf_investigacion`: `table_angular` deja de valer 1 y pasa a la tabla de lámina `SLAB-T0.80`, T(θ)/T(0) = 0,8^(1/cos θ − 1), con θ el ángulo de cada rayo respecto a la normal del tablero (0,97 a 30°, 0,91 a 45°; constante desde 80°). Es un cambio de datos: el código no cambia. Los perfiles sintéticos de autoconsistencia conservan 1.
- Con T₀ = 0,8 fijo y sin corrección angular, la dosis calculada en haces oblicuos crecía con el ángulo respecto a medidas en maniquí (unos +6 % a 45°). Con la tabla de lámina esa tendencia desaparece y los haces a incidencia normal no cambian. El estudio está en la memoria.

## 0.8.0 · noviembre de 2026

### Factores de superficie y mesa del Azurion

- `surface_factors.aluminium_interpolation = linear_between_families`: interpolación lineal auditada entre familias de Al adyacentes, sin extrapolación. Antes, un Al total no tabulado detenía el cálculo (por ejemplo, 3,1 + 1,8 mm Al).
- Perfiles Azurion: la columna lateral de `S` pasa de `null` a +1 (hacia la cabecera). Lo establecen desplazamientos de mesa conocidos en RDSR externos del Azurion, que confirman también los signos longitudinal y de altura con ganancia unitaria (±1 cm).

## 0.7.0 · noviembre de 2026

### Colocación del paciente: una sola cadena TC → tablero → isocentro

- La malla se coloca siempre con `p_I(k) = R_T←C p_C + t_T←C + t_0 + S (m_k − m_0)` ([Sistemas de referencia](docs/sistemas_de_referencia.md)). Desaparecen la ruta provisional heredada (`provisional_ct_to_table`, `table_room_offset_mm`) y las colocaciones específicas del XCAT y del TC sin registro (`ct_placement.py`).
- Cada eslabón es medido o estimado, con su hipótesis guardada en `configuracion_efectiva.json` y en `placement_chain`:
  - `M_T←C` estimado: postura codificada del RDSR, punto diana del TC, espalda sobre la colchoneta, distancia a la cabecera.
  - `t_0, m_0` estimados: punto diana en el isocentro en el evento de referencia (`--evento-referencia`).
- `S` admite lecturas sin caracterizar (`null`). Si esa lectura cambia, el cálculo se detiene en lugar de suponer un sentido. Nueva herramienta `table_calibration` que obtiene `S` de movimientos de un solo eje (tomas 4–6 de «Calibración geométrica»).
- Perfiles Azurion: se retira la geometría heredada (`table_matrix`, origen y altura de mesa), que asignaba las lecturas longitudinal/lateral al revés que la configuración Radimetrics de la sala.
- DermaDose Surface registra `anchor_definition` en `registro_tc.json`.

## 0.6.0 · noviembre de 2026

La física del modelo no cambia: mismas ecuaciones, convenciones angulares, tablas y factores. En los casos de regresión comparados, los mapas, las métricas y la media de 1 cm² son idénticos a los de 0.5.3.

### Correcciones

- Tablas espectrales derivadas (`derived_mrc200_nominal`, `derived_azurion_spekpy`, `derived_azurion_qc_conditional`): Git convertía sus finales de línea y el SHA-256 dejaba de coincidir fuera de Windows. Ahora se conservan byte a byte (`-text`).
- `mesh_convergence` llamaba a un método inexistente.
- La propagación de incertidumbre descartaba el desplazamiento del paciente con registro TC–tablero provisional.
- El panel de factores del visor 3D quedaba siempre vacío.
- La sustitución por factores históricos resolvía rutas desde la carpeta de trabajo.
- El presupuesto parcial de incertidumbre nombraba `bsf`/`f_skin` con el proveedor tabulado.
- La colocación automática leía la postura del texto del RDSR en lugar de sus códigos.

### Rendimiento y memoria

- Primera entrada por proyección central vectorizada (`numpy_central_projection_cpu`), con Trimesh/VTK como respaldo (`DERMADOSE_RAY_BACKEND=trimesh`).
- Interpolación tabulada vectorizada, idéntica bit a bit.
- Mapas por evento dispersos en memoria (`EventMaps`) y en el visor HTML.
- Caché de geometrías limitada por memoria (256 MB) en lugar de dos entradas fijas.
- La búsqueda de la media de 1 cm² termina en cuanto ningún candidato puede mejorarla.

### Salidas y uso

- `resultados.json` añade `max_air_kerma_gy` (etapas `free_air` y `calibrated_air`) o `max_modeled_surface_dose_gy` (`skin_dose`), `psd_point_definition` y `dose_medium`, según la propuesta de la memoria (sección 2.4.1). `psd_point_gy` se conserva.
- Tiempos por fase en `performance`: preparación, proyección, dosimetría y métricas. El resultado de `run` añade la exportación.
- Progreso por evento con su duración. Opción `--quiet` en `run` y `demo`.
- Avisos para claves desconocidas en el JSON de equipo; los nombres que empiezan por `_` se consideran comentarios.
- Unidades UCUM adicionales en el lector RDSR.

### Pruebas

- Nuevas pruebas del núcleo de visibilidad (contra fuerza bruta), de integridad de datasets y del contrato de salida.
