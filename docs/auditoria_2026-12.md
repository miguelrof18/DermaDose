# Auditoría técnica de DermaDose · diciembre de 2026

Rama: `auditoria-integral-2026-12`, desde `main` en `ea0cb60`. Ningún cambio se ha llevado a `main`.

## 1. Resumen ejecutivo

DermaDose llega a esta auditoría en buen estado: la cadena de magnitudes (Ka,r → kerma en aire en la piel → kerma incidente corregido → dosis en agua en superficie) está bien definida y trazada, las unidades se normalizan en el lector, las tablas de Benmakhlouf se usan con el formalismo correcto y sin extrapolación, y la geometría de sala (TC → tablero → isocentro) está documentada y probada.

La revisión ha encontrado dos problemas que pueden producir resultados erróneos o impedir el cálculo con datos reales, y varias mejoras de rendimiento y robustez:

| ID | Área | Clase | Gravedad | Estado |
|---|---|---|---|---|
| F1 | Geometría | Error demostrado frente a la norma DICOM | Alta | Corregido; pendiente de validación con maniquí |
| F2 | Lectura RDSR | Error demostrado frente a la norma DICOM | Alta (compatibilidad) | Corregido; pendiente de RDSR reales con valores por pulso |
| F3 | Factores de superficie | Limitación del dominio tabulado | Media | Opción conservadora añadida; por defecto sin cambios |
| F4 | Rendimiento | Mejora | Media | Implementado y verificado (salida idéntica bit a bit) |
| F5 | Arquitectura | Mejora | Baja | Implementado y verificado |
| F6 | Compatibilidad | Error menor | Baja | Corregido |
| F7 | Documentación | Aclaración de convenio | Informativa | Documentado |

Con un paciente HFS o un RDSR sin postura y la configuración por defecto, **los resultados dosimétricos no cambian**: los mapas son idénticos bit a bit en las pruebas de rendimiento.

## 2. Entorno y alcance de la verificación

El entorno de la auditoría no tenía acceso a la red para instalar paquetes: faltaban `pydicom`, `trimesh`, `rtree`, `plotly`, VTK y SpekPy. Consecuencias:

- **Ejecutadas:** 7 de los 14 módulos de pruebas existentes (29 pruebas) y 3 módulos nuevos (30 pruebas). Resultado: 59 de 59 correctas.
- **No ejecutadas:** `test_engine_outputs`, `test_pipeline`, `test_raytrace_segments`, `test_registered_geometry`, `test_review_physics`, `test_surface_factors` y `test_table_reference`, que generan RDSR con `pydicom` o leen mallas con `trimesh`. **Hay que ejecutarlas antes de fusionar la rama** (`python -m pip install -e ".[test]"` y `python -m pytest`). El análisis de sus aserciones no muestra conflictos con los cambios (sección 7), pero no está verificado.
- El módulo de Slicer (VTK) y la generación de espectros (SpekPy) se han revisado por lectura, sin ejecutarlos.
- Las comparaciones de rendimiento de extremo a extremo usan la malla XCAT incluida, refinada por subdivisión, con un objeto de malla mínimo en NumPy. Cubren la proyección, la visibilidad y la dosimetría, no la carga de STL ni las métricas de vecindad.

## 3. Flujo reconstruido

1. `rdsr.read_rdsr` recorre el árbol SR por códigos (TID 10003/10003B/10003C), convierte a Gy, Gy·m², mm y grados, y conserva los valores originales.
2. `engine.calculate` aplica el perfil (Azurion: recuperación auditada de distancias), valida la postura frente al registro TC–tablero, normaliza el sistema de mesa y valida cada evento.
3. `patient.sample_patient` carga la malla (cerrada, orientada, una sola componente) y toma un punto por cara (centroide).
4. `geometry.project` sitúa foco, campo y malla en la sala (`p_I(k) = R_T←C p_C + t_T←C + t_0 + S (m_k − m_0)`), selecciona las caras dentro del campo divergente y orientadas al foco, y `raytrace.visible_faces` conserva solo la primera entrada.
5. `engine._dose`: `K = Ka,r (d_RP/r)²`, multiplicado por CF, perfil medido, transmisión de mesa por rayo, y k_BS·k_f tabulados según kVp, Cu, Al y el lado del campo en el plano normal al haz a la profundidad local.
6. Suma de eventos en coordenadas del paciente, PSD puntual, media de 1 cm² y métricas de superficie.

## 4. Auditoría física y dosimétrica

### Comprobado como correcto

- **Inversa del cuadrado.** La distancia euclídea foco–punto es la correcta para un foco puntual con intensidad uniforme por ángulo sólido. Prueba analítica nueva en cada punto irradiado de un plano (tolerancia relativa 10⁻¹²).
- **Área de campo para el BSF.** Se evalúa en el plano normal al eje a la profundidad axial de cada punto, coherente con la definición de Benmakhlouf (campo en la superficie del maniquí, perpendicular al haz).
- **Formalismo superficial.** `k_BS` es el cociente de kerma en aire en la superficie del agua (primario + retrodispersión) y el incidente en aire libre; `k_f` el cociente agua/aire con el espectro total en superficie. Su producto multiplica un kerma incidente en aire libre, sin retrodispersión, como exige el perfil (`incident_kerma_basis`). No hay doble conteo: la configuración rechaza `bsf`/`f_skin` junto a tablas y `table_total` junto a `table_normal`/`table_angular`.
- **Mesa.** `T₀·T₀^(1/cos θ − 1) = T₀^(1/cos θ)`, con θ por rayo respecto a la normal del tablero, solo para segmentos que atraviesan el volumen del tablero. La geometría del tablero en I (origen en la cabecera, extensión hacia los pies, grosor bajo la cara superior) es coherente con `ROOM_FROM_I`.
- **Unidades.** Conversiones UCUM del lector (mGy, dGy·cm², cm, m, µA·s) con prueba nueva. La colimación DICOM (113788/113789/113790) se define en el plano del receptor (TID 10003B, filas 23–25) y el lector la marca como `detector`.
- **Suma de eventos.** UID repetidos rechazados; el barrido uniforme conserva el Ka,r del evento; la suma de dos eventos idénticos duplica el mapa (prueba nueva).
- **Rotaciones de postura** (`POSE_ROTATIONS`): propias y coherentes con LPS y el marco del tablero.
- **Ka,r en el punto de referencia.** Se usa la distancia foco–punto de referencia del propio evento (113737).

### F1 · Ángulos del arco con posturas distintas de HFS (corregido)

DICOM define *Positioner Primary Angle* y *Secondary Angle* respecto al paciente (+LAO hacia su izquierda; +CRA hacia su cabeza). El motor aplicaba los ángulos en los ejes de la sala con signos caracterizados en HFS. En la cadena registrada, la malla de un paciente FFS entra en la sala girada 180° (`R_T←C = diag(−1, 1, −1)`), pero el haz no: un LAO 30° de un equipo conforme a DICOM iluminaba el lado derecho del paciente, y un craneal su lado caudal. En decúbito prono, el convenio DICOM sitúa 0° en el lado anterior del paciente, es decir, bajo la mesa.

Cambio (`geometry.positioner_pose_rotation`): con `geometry.positioner_angle_reference = "patient"`, el haz se construye en ejes del paciente y se gira con `Q = ROOM_FROM_I · R(postura) · ROOM_FROM_Iᵀ` (identidad en HFS). Con `"equipment"` se conserva el comportamiento anterior. Sin declarar, FFS, HFP y FFP detienen el cálculo con un mensaje, porque el comportamiento real de cada fabricante no está documentado aquí. El modelo sintético sin registro ya está en ejes del paciente y no cambia.

**Pendiente:** comprobar con maniquí, en FFS, qué convenio usa el Azurion de Hemodinámica 1 y declararlo en el perfil.

### F3 · Campos pequeños (opción añadida)

Las tablas empiezan en 5 cm de lado. Un campo de 6 × 6 cm en un detector a 1200 mm mide unos 3,3 cm a 650 mm del foco, y el cálculo se detenía. En todas las tablas clínicas incluidas, k_BS·k_f crece de forma monótona con el lado del campo (prueba nueva sobre los cinco conjuntos de datos; C(10 cm)/C(5 cm) ≥ 1,034). La nueva política opcional `clamp_small_field_conservative` evalúa esos puntos en 5 cm, lo que solo puede sobrestimar el factor, y lo registra en `field_side_clamp`. No se aplica a kVp, Cu, Al ni a campos mayores que 35 cm. El valor por defecto sigue siendo `error`. No se ha activado en ningún perfil.

### Aproximaciones y limitaciones que se mantienen

| Tema | Clase | Comentario |
|---|---|---|
| BSF sin corrección de incidencia oblicua | Requiere datos | `skin_angle_deg` ya se calcula; falta una tabla publicada o medida. No se ha inventado ningún factor. |
| Endurecimiento del haz por la mesa en el BSF | Aproximación | La calidad del evento se usa como proxy; la mesa solo escala el kerma. |
| Efecto talón y perfil | Requiere datos | Solo con `beam_profile` medido. |
| Paciente rígido y colchoneta | Limitación del modelo | Sin deformación ni respiración. |
| PSD puntual en centroides | Limitación numérica | Depende de la resolución de la malla; existe `mesh_convergence`. |
| Orientación del rectángulo de colimación | Aproximación | Ancho y alto se asumen alineados con los ejes transversales del haz; no se lee la rotación del detector. |
| Presupuesto de incertidumbre | Limitación declarada | Cuadratura de máximos configurados; la propagación por muestreo está separada. |
| Mesa inclinada | Política estricta | Cualquier inclinación informada distinta de 0 (tolerancia 10⁻⁶°) detiene el cálculo con mesa calibrada. |

## 5. Auditoría DICOM y RDSR

### F2 · Valores por pulso (corregido)

TID 10003B admite multiplicidad 1-n en KVP (fila 11), X-Ray Tube Current (12) y Exposure (15): un único valor medio (o total, en Exposure) o un valor por pulso cuyo número debe coincidir con Number of Pulses (113768). El lector exigía un único valor y detenía todo el RDSR. Ahora:

- KVP y corriente: media de los valores por pulso.
- Exposure: suma, solo si el número de valores coincide con Number of Pulses.
- Si existe Number of Pulses y no coincide, se detiene. Los demás conceptos con valores distintos siguen siendo un error.
- Trazabilidad: `quality[campo] = mean_of_per_pulse_values` o `sum_of_per_pulse_values`, y `original.per_pulse_aggregation` con número, mínimo y máximo.

El kVp solo interviene en la consulta de k_BS·k_f, que varía poco con él; la media es la magnitud que la propia norma prevé para un valor único.

### F7 · Convenio de las lecturas de mesa (documentado)

La documentación atribuía a Philips que la lectura «longitudinal» mueva izquierda–derecha. Es la definición literal de DICOM (CID 10008): 113751 es positiva hacia la izquierda del paciente HFS y 113752 hacia su cabeza. El Azurion solo invierte el sentido de 113753 (DICOM: positiva hacia abajo).

### Otros puntos revisados

- Identificación de eventos por código (113706), UID obligatorio y plano de adquisición. Los totales acumulados se comparan con la suma por evento con un 2 % de tolerancia (aviso).
- Filtros: material por código, rango mínimo/máximo, sin sustituir Al por Cu.
- Postura por códigos SNOMED/SRT, no por texto.
- **F6:** `azurion.inspect_azurion` exigía exactamente «Philips»/«Azurion»; ahora acepta variantes como «Philips Medical Systems» o «Azurion 7 M20». El cálculo ya no dependía del nombre del equipo (`matches_device` es informativo).

## 6. Rendimiento

### F4 · Cambios

- `raytrace.visible_faces`: los predicados por triángulo (de frente al foco, delante del plano focal, más cerca que el objetivo más profundo, caja proyectada sobre los objetivos) son las mismas expresiones que antes, pero se evalúan primero con datos baratos (profundidad por vértice) y las coordenadas proyectadas se calculan una vez por vértice. En el bucle de pares, un par cuya profundidad mínima no queda delante del objetivo se descarta antes del test baricéntrico: el punto de cruce está dentro del triángulo, así que su profundidad es al menos la del vértice más cercano y el parámetro de cruce sería ≥ 1 (exacto, con un margen de 10⁻⁷ frente a errores de redondeo de 10⁻¹⁵).
- `geometry.project`: reutiliza `n·(−Δ)` y las proyecciones transversales, que se calculaban dos veces.

### Verificación de igualdad

- 239 configuraciones aleatorias (icosfera, toro, XCAT de 48 600 caras, maniquí de pySkinDose): máscaras idénticas a las del núcleo original, incluidos los casos en que el núcleo debe ceder al trazador de referencia.
- XCAT refinado a 3,1 millones de caras, cuatro haces: SHA-256 de las máscaras idéntico (`c3bb1d40ed2a850b`).
- Motor completo: SHA-256 del mapa de dosis idéntico en todas las pruebas.

### Resultados (CPU del entorno de la auditoría)

| Prueba | Antes | Después | Factor |
|---|---|---|---|
| Visibilidad, 3,1 M caras, 4 haces (`tools/benchmark_visibility.py --levels 4`) | 3,93 s | 1,71 s | 2,3 |
| Motor, 194 000 caras, 60 eventos, `skin_dose` | 1,17 s | 0,75 s | 1,5 |
| Motor, 777 000 caras, 40 eventos, `calibrated_air` | 6,26 s | 4,15 s | 1,5 |
| Motor, 3,1 M caras, 20 eventos, `calibrated_air` | 16,97 s | 11,92 s | 1,4 |

Con 3,1 millones de caras, el coste restante de `project` está en las operaciones sobre todos los puntos de la superficie (unos 0,3 s por evento): ver recomendaciones.

### F5 · Dependencias

`pydicom` y `trimesh` se importaban al cargar módulos de física (`rdsr`, `patient`, `mesh_processing`), de modo que las tablas, la geometría y el motor con superficies analíticas no podían usarse ni probarse sin ellas. Ahora se importan solo al leer un DICOM o una malla. No cambia el comportamiento con las dependencias instaladas.

## 7. Pruebas

Nuevas (no necesitan `pydicom` ni `trimesh`):

- `tests/test_analytic_physics.py`: inversa del cuadrado en cada punto, borde del campo, factores por etapa (0,8; 1,25·1,05·0,8), suma de eventos y barridos, unidades en el motor, simetría de un cilindro (AP y laterales), postura y ángulos (HFS sin cambios, FFS reflejado en ambos ejes, prono, `equipment` igual que antes, rotaciones propias, modelo sintético sin giro).
- `tests/test_rdsr_values.py`: conversión de unidades, media de kVp por pulso, comprobación con Number of Pulses, suma de Exposure, conceptos de valor único repetidos.
- `tests/test_surface_factor_domain.py`: monotonía de k_BS·k_f con el campo en las cinco tablas, recorte conservador y sus límites.

Análisis de las pruebas no ejecutadas frente a los cambios:

- Calidad `present` para valores únicos: sin cambios.
- Eventos sintéticos sin postura: el haz no cambia.
- Auditoría de factores: solo se añade la clave `field_side_clamp`; ninguna prueba compara el diccionario completo.
- Informe de evento: solo se añade `positioner_angle_frame`.
- `test_invalid_provider_configuration_fails` sigue rechazando `out_of_domain = "clip"`.

## 8. Archivos modificados

| Archivo | Cambio |
|---|---|
| `skindose_verifier/geometry.py` | F1 (`positioner_pose_rotation`), F4 (`project`) |
| `skindose_verifier/engine.py` | Registro de `positioner_angle_frame` por evento |
| `skindose_verifier/rdsr.py` | F2 (valores por pulso), F5 (importación diferida) |
| `skindose_verifier/raytrace.py` | F4 (núcleo de visibilidad) |
| `skindose_verifier/surface_factors.py` | F3 (política `clamp_small_field_conservative`) |
| `skindose_verifier/patient.py`, `mesh_processing.py` | F5 |
| `skindose_verifier/azurion.py` | F6 |
| `docs/configuracion.md`, `docs/sistemas_de_referencia.md`, `README.md`, `CHANGELOG.md` | Documentación |
| `tools/benchmark_visibility.py` | Prueba de rendimiento reproducible |
| `tests/test_analytic_physics.py`, `test_rdsr_values.py`, `test_surface_factor_domain.py` | Pruebas nuevas |

## 9. Cambios posibles en los resultados dosimétricos

- HFS o sin postura, configuración por defecto: ninguno (bit a bit).
- FFS, HFP o FFP con cadena registrada: el cálculo se detiene hasta declarar el convenio. Con `equipment`, igual que antes; con `patient`, el haz se refleja respecto a la versión anterior.
- RDSR con valores por pulso: antes no se calculaban; ahora sí, con kVp medio.
- `clamp_small_field_conservative`: solo si se activa; sobrestima k_BS·k_f en los puntos afectados.

## 10. Clasificación del trabajo

**Implementado y verificado:** F4 (salida idéntica y medida), F5, F6, pruebas analíticas, documentación del convenio de mesa (F7).

**Implementado, pendiente de validación:**

- F1: falta confirmar con maniquí el convenio del equipo.
- F2: falta un RDSR real con valores por pulso (por ejemplo, de otro fabricante).
- F3: la monotonía está comprobada en las tablas, no en campos menores de 5 cm.
- Ejecución completa de la batería con `pydicom` y `trimesh`.

**Propuesto, no implementado:**

1. Leer los ángulos del sistema de isocentro (TID 10003C, filas 12–20: *Positioner Isocenter Primary/Secondary Angle* y posiciones de mesa respecto al isocentro). Al estar en ejes del equipo, eliminarían la ambigüedad de F1 en los equipos que los informen.
2. Integración continua (GitHub Actions) con `pytest` y las dependencias completas: hoy nada impide fusionar con pruebas rotas.
3. `Projection` dispersa (solo puntos dentro del campo): unos 0,3 s menos por evento con 3 M caras. Requiere adaptar las pruebas que inspeccionan arrays completos.
4. Histograma dosis–área en O(N log N) con suma acumulada en lugar de 101 pasadas.
5. Tolerancia configurable para la inclinación de mesa informada.
6. Factor de incidencia oblicua para el BSF, cuando exista una referencia publicada o medidas propias.
7. `EJECUTAR_EJEMPLO.bat` está guardado con CRLF en el índice, pero `.gitattributes` lo normaliza (`text eol=crlf`): en Linux aparece siempre como modificado. Se corrige con `git add --renormalize EJECUTAR_EJEMPLO.bat`. No se ha tocado.
