# Cambios

## Sin publicar

### Auditoría de diciembre de 2026 (rama `auditoria-integral-2026-12`)

Informe completo en [docs/auditoria_2026-12.md](docs/auditoria_2026-12.md).

- **Ángulos del arco con posturas distintas de HFS.** DICOM define los ángulos primario y secundario respecto al paciente, pero el motor los aplicaba siempre en los ejes de la sala. Con la cadena registrada y una postura FFS, HFP o FFP en el RDSR, el haz podía quedar reflejado (izquierda–derecha y cabeza–pies en FFS). Nuevo `geometry.positioner_angle_reference` (`patient` o `equipment`); sin él, esas posturas detienen el cálculo con un mensaje. HFS y RDSR sin postura no cambian. Cada evento registra `positioner_angle_frame`.
- **Valores por pulso en el RDSR.** DICOM (TID 10003B) admite varios valores de KVP, corriente y Exposure, uno por pulso. El lector detenía todo el RDSR. Ahora toma la media de kVp y corriente y la suma de Exposure (solo si coincide con Number of Pulses), y lo registra en `per_pulse_aggregation`. Los demás conceptos repetidos con valores distintos siguen siendo un error.
- **Campos pequeños con factores tabulados.** Nueva política opcional `surface_factors.out_of_domain = clamp_small_field_conservative`: un lado local menor que 5 cm se evalúa en 5 cm, lo que sobrestima k_BS·k_f porque crece con el campo en todas las tablas incluidas (prueba automática). Por defecto se sigue deteniendo.
- **Rendimiento.** El núcleo de visibilidad descarta triángulos con datos baratos antes de reunir coordenadas y omite pares cuya profundidad mínima no queda delante del objetivo (prueba exacta). Máscaras idénticas en 239 configuraciones aleatorias y en el XCAT refinado; 2,3 veces más rápido con 3,1 millones de caras. `project` reutiliza productos ya calculados. Mapas de dosis idénticos bit a bit en las pruebas de rendimiento. Herramienta `tools/benchmark_visibility.py`.
- **Dependencias.** `pydicom` y `trimesh` se importan solo al leer DICOM o mallas; el motor, las tablas y la geometría analítica funcionan y se prueban sin ellas.
- `azurion.inspect_azurion` acepta variantes del fabricante y modelo («Philips Medical Systems», «Azurion 7»).
- Nuevas pruebas: soluciones analíticas (inversa del cuadrado, factores por etapa, suma de eventos, simetría), conversión de unidades del RDSR, valores por pulso, postura y ángulos, dominio de los factores superficiales.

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
