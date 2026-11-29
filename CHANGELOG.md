# Cambios

## Sin publicar

### Perfil de equipo v2

- Nuevo formato de perfil, `profile_schema: dermadose.equipment/2`: un JSON por secciones (identificación, geometría, mesa, tubo, dosimetría) en el que cada dato de caracterización lleva valor, estado (`measured`, `manufacturer`, `literature`, `assumed`) y fuente obligatoria. Pensado para que otro centro describa su equipo sin tocar el código. Documentado en `docs/perfil_de_equipo.md`.
- Se traduce al formato interno antes de que lo lea el motor, así que el cálculo no cambia y los perfiles anteriores siguen funcionando. El lanzador reconoce ambos formatos. Los informes incluyen `equipment_characterization` con los datos y estados del perfil.
- `python -m skindose_verifier.equipment_profile`:
  - `check`: valida el perfil, informa de qué está medido, qué es supuesto y qué no se ha declarado, y de cómo medir cada supuesto.
  - `migrate`: convierte un perfil anterior sin perder nada (comprobado con los seis perfiles que trae el repositorio); todos los datos quedan como `assumed` hasta que se revisan.
  - `schema`: esquema JSON (`skindose_verifier/data/equipment_profile.schema.json`) para autocompletar y validar al editar.
- Una única tabla de campos en el código genera la traducción, el esquema y el informe, de modo que no se desincronizan; hay pruebas que lo comprueban.
- Nuevo `config/azurion_perfil_v2.json`: el perfil del Azurion en el formato nuevo, equivalente al anterior (con prueba).
- Límite: `check` valida el perfil, no el equipo. La lectura de la colimación del RDSR sigue usando los conceptos de Philips; otros fabricantes necesitan su adaptador.

### Endurecimiento del haz por la mesa

- Nuevo bloque opcional `table_hardening`: B·f de las celdas bajo la mesa se multiplica por el cociente espectral entre el haz endurecido (Al extra t/cos θ) y el no endurecido, con el mismo método de las tablas derivadas (Eq. 13, SpekPy). Sin el bloque, el cálculo no cambia.
- No se añade la mesa como Al extra en las tablas: en el dataset del Azurion las familias de Al terminan 1,1 mm por encima de la base y no cubren una mesa de ~1 mm con oblicuidad.
- El aluminio equivalente de la mesa (`equivalent_al_mm`) es obligatorio y con procedencia; no se supone. La tabla lleva suma de comprobación y no se extrapola. Solo actúa en `skin_dose` y requiere `surface_factors`.
- Corrige B·f y deja T como está configurada. El informe recoge el cociente aplicado y la transmisión que implican los mismos espectros, para compararla con la configurada.
- Herramienta `python -m skindose_verifier.hardening` para generar la tabla. Documentado en `docs/configuracion.md`. No se incluye ninguna tabla generada y las pruebas usan un generador de espectros sustituto con atenuación conocida.

### Efecto talón calculado

- Nuevo bloque opcional `tube_heel` en la configuración: un perfil relativo de kerma P(kV, Cu, ángulo) calculado con espectros fuera de eje de SpekPy, normalizado al rayo central y sin la parte de inverso del cuadrado, que el motor ya aplica. Sin el bloque, el cálculo no cambia.
- La orientación del tubo (`anode_cathode_axis`, `cathode_sign`, `orientation_source`) es obligatoria y no se supone. La tabla lleva suma de comprobación, se rechaza si se modifica y no se extrapola fuera de su rango.
- `tube_heel` excluye `factors.beam_profile` para no contar el efecto dos veces. El informe recoge la procedencia del perfil y lo lista entre las incertidumbres no cuantificadas.
- Herramienta `python -m skindose_verifier.heel build|report` para generar y revisar la tabla. Documentado en `docs/configuracion.md`.
- No se incluye ninguna tabla generada: se calcula una vez por tubo. Las pruebas usan un SpekPy sustituto con anisotropía conocida, de modo que comprueban el álgebra y la conexión, no la física de SpekPy.


### Ejemplo, referencia de mesa y anclaje

- El evento de referencia de la mesa pasa a ser `kerma_weighted`: el evento más cercano a la mediana de las lecturas de mesa ponderada por Ka,r, es decir, la posición de trabajo. Antes era el primer evento. `--evento-referencia first|max_kerma|N` sigue disponible.
- Errores claros cuando:
  - el perfil Azurion es anterior a 0.7.0;
  - el anclaje de hombros no es coherente con la malla;
  - la distancia hombros–cabecera es menor de 150 mm (por ejemplo, 40 escrito en cm); en este caso también se rechaza al exportar desde DermaDose Surface.
- El visor 3D distingue el punto diana del anclaje del registro.

### Isodosis visibles sobre la malla

- `mapa_3d.png` con malla: vistas ortogonales posterior, anterior y laterales con oclusión real (z-buffer) e isodosis del 25, 50 y 75 % del máximo. Antes, con más de 200 000 caras, era una nube de puntos muestreados sin oclusión y la piel anterior tapaba los campos de la espalda.
- Las curvas del mapa estático ignoran los huecos de los pliegues de la malla y las islas de menos de 2 cm², se suavizan ligeramente y llevan la etiqueta del nivel cuando hay sitio. Es solo el trazado: el mapa de color sigue mostrando la dosis de cada cara.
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
