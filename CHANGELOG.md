# Cambios

## Sin publicar

### Instalación

- Nuevo `INSTALAR_DERMADOSE.bat`: busca Python 3.10 o posterior (lanzador `py`, `python` del PATH o la instalación por usuario) y, si no hay, ofrece instalar Python 3.12 con `winget`; crea `.venv`, instala DermaDose y ofrece un acceso directo en el escritorio. `--recrear` rehace el entorno.
- `EJECUTAR_DERMADOSE.bat` y `EJECUTAR_EJEMPLO.bat` comprueban el entorno con `herramientas/entorno.py comprobar` y llaman al instalador cuando falta, cuando el `.venv` se creó en otra carpeta u otro equipo, cuando carga DermaDose de otra copia o cuando cambia `pyproject.toml`. Antes bastaba con que `pip show dermadose` respondiera, así que un entorno copiado o con dependencias antiguas no se reparaba.

### Informe dosimétrico

- Cabecera con los logos del Servicio Cántabro de Salud y del Hospital Universitario Marqués de Valdecilla y el «Servicio de Radiofísica y Protección Radiológica», sobre una línea azul. El informe lo emite siempre el servicio de física: desaparece el campo «Centro y servicio» del perfil de la sala y la opción `--centro`.
- Pie de página: «Informe dosimétrico del procedimiento intervencionista», el identificador del informe, la fecha de emisión y «Página x de y».
- La identificación del procedimiento incluye la hora de fin (último evento más su duración).
- La valoración ya no muestra avisos sobre datos del RDSR completados u omitidos (p. ej., SID nula); pasan a una nota técnica al final de la hoja II.

### Factores por defecto

- Perfiles: nueva sección «Factores por defecto» (`default_factors`) para salas sin caracterizar. Admite a mano el factor de calibración, la transmisión de mesa y colchoneta, la retrodispersión y la conversión aire–agua. Cada uno se usa si falta el dato del perfil, si no se puede calcular en un evento o, con «Usar siempre estos factores», en todos. Un botón rellena los que estén en blanco con valores orientativos.
- Los eventos fuera de las tablas o sin kVp o filtración ya no detienen el cálculo si el perfil tiene factores por defecto; sin ellos, nada cambia. El uso queda en los avisos, en cada evento de los resultados, en la incertidumbre y en una nota del informe PDF.
- «Factor de calibración del kerma» se puede dejar en «No indicar» si hay uno por defecto.

### Limpieza

- Se retira del servidor lo que quedó sin uso al quitar «Casos» del menú: crear, editar y calcular casos sueltos, el lote, la comparación de casos y de perfiles y el resumen por procedimiento. Un caso suelto se calcula desde la línea de órdenes; las carpetas de casos existentes y sus resultados se siguen leyendo.
- Se borra `actualizar_dermadose.py`, que el lanzador ya no llamaba.
- `device.institution` se ignora en los perfiles: la cabecera del informe es siempre la del servicio.
- Documentación: README nuevo, índice en `docs/README.md` y una sola guía de la aplicación (`docs/aplicacion.md`) en lugar de las seis de las entregas. Corregidos datos antiguos de perfiles, maniquíes y visor.
- `.gitignore`: las carpetas de casos de `examples/` y las bases `*.sqlite` no se incluyen en Git.

### Otros

- Perfiles, calibración de la mesa: la altura del isocentro medida con la regla puede ser negativa (isocentro por debajo de la cara superior del tablero, como en Hemodinámica 1: −155 mm). Antes «Aplicar calibración» la rechazaba con «Comprueba las medidas de la regla…», aunque el perfil guardado ya tuviera ese valor.
- Salas: la cola calcula varios procedimientos a la vez. «Procedimientos a la vez» (1–8, por defecto 1) en la página de salas; se guarda en la preferencia `paralelo` y se aplica sin reiniciar. Cada cálculo ocupa unos 0,7 GB de memoria. La base `dermadose.sqlite` espera hasta 60 s a que otro cálculo termine de registrarse en vez de fallar.
- Factores de retrodispersión y agua/aire: nueva opción `dosimetry.surface_factors = "benmakhlouf_chr"` («Benmakhlouf por CHR medida y tamaño de campo» en Perfiles). Busca la tabla 3 de Benmakhlouf et al. (2011) por la CHR de cada evento, interpolada entre las CHR medidas del perfil, y el lado del campo, en vez de por kV, Al y Cu, así que sirve aunque el filtrado del tubo no coincida con ningún haz tabulado (con `benmakhlouf_2011`, el Azurion de Hemodinámica 1 fallaba con cualquier filtro de Cu: «No hay una rejilla de CHR con 4,27 mm de Al fijo»). La mesa y la colchoneta usan las mismas CHR medidas. No necesita SpekPy. En los 6 RDSR de Hemodinámica 1, la PSD queda un 0,0–2,0 % por debajo de la del modelo espectral. La CHR medida se prolonga en línea recta hasta 10 kV fuera de las tensiones medidas (escopia a 55 kV), anotado en la auditoría. Los perfiles distribuidos siguen con `spectral`.
- Perfiles: «La colchoneta atenúa» deja de ser un desplegable aparte. Junto al «Espesor de la colchoneta sin carga» hay ahora una casilla «Considerarla en el modelo de atenuación» (marcada por defecto) que guarda `table.mattress.attenuates`. Sin marcar, la colchoneta solo cuenta su espesor para colocar al paciente. El cálculo no cambia.
- Salas: al abrir DermaDose, los procedimientos interrumpidos al cerrarse el programa (o por un apagado o reinicio) vuelven solos a la cola («Relanzado al abrir DermaDose»). No se relanzan los que ya se interrumpieron 3 veces, ni los cancelados ni los fallidos: siguen con «Reintentar».
- Aplicación: mientras hay cálculos en la cola, Windows no suspende el equipo por inactividad (`SetThreadExecutionState`; la pantalla se puede apagar y la sesión bloquear). Al vaciarse la cola vuelve a poder suspenderse. Cerrar la tapa o suspender a mano sigue suspendiendo; el cálculo continúa al despertar.
- Informe PDF: nueva métrica «Piel con 1 Gy o más» en la hoja resumen (ya estaba en la hoja 2) y área ≥ 1 Gy en el histograma dosis-área. Si se alcanza 1 Gy, los mapas de piel (hojas 1 y 2) dibujan la isodosis de 1 Gy (línea punteada), junto a las de 2 Gy (continua) y 3 Gy (discontinua), y la barra de color y el pie de figura la indican.
- Resultados: la malla de la superficie se guarda una sola vez por maniquí y colocación, en `_mallas/<huella>.npz` de la carpeta de casos (o `~/.dermadose/mallas`), y `mapa_dosis.npz` guarda solo la dosis y la huella SHA-256 de la malla (formato `dermadose-map-3`). Cada procedimiento pasa de unos 5,5 MB a 1 MB. Los resultados no cambian (2018-09-18 con la emulación de Radimetrics: 0,4381 Gy). Los mapas anteriores se siguen leyendo; `python -m dermadose.base CARPETA --compactar` pasa su malla a `_mallas`.
- Aplicación: el visor 3D ya no se genera por defecto al calcular (unos 80 MB y casi un minuto por procedimiento). En «Mapa 3D», «Generar visor 3D» recalcula el procedimiento con el visor. La opción «Generar visor 3D al calcular» de la sala o del caso lo sigue generando siempre; las salas que ya la tenían marcada la conservan.
- Se borran `dermadose/salida/xlsx.py` y `tests/test_eventos_excel.py`, que quedaron sin quitar al retirar `eventos.xlsx`.
- Resultados: ya no se escribe `eventos.xlsx` (se retira el libro Excel de eventos y su escritor). Al recalcular un caso se borra el `eventos.xlsx` que hubiera en `resultados/`. `eventos.csv` no cambia, y los parámetros y factores por evento siguen en `auditoria/resultados.json.gz`.
- Colchoneta: nuevo campo `table.mattress.attenuates` (true por defecto; «La colchoneta atenúa» en Perfiles). Con false solo cuenta su espesor para colocar al paciente. Perfil de emulación de Radimetrics: colchoneta de 65 mm que no atenúa (antes 0 mm), como en dosis_piel.
- Perfil de emulación de Radimetrics: grosor del tablero (`table.size_mm`) de 30 a 6 mm. El espesor equivalente de carbono para la atenuación (`table.tabletop.thickness_mm`) pasa de 5 a 6 mm, como el programa de referencia dosis_piel.
- Hombros a **300 mm** del borde de cabecera: valor de `patient.shoulders_from_head_edge_mm` en todos los perfiles distribuidos y valor por defecto (antes 400 mm).
- Perfiles de Hemodinámica 1 (y sus ejemplos): referencia lateral de la regla a **175 mm del borde derecho** (`isocenter_on_table_mm[0]` = −75 mm; antes −232,5, «17,5 mm»). Coincide con el programa de referencia `dosis_piel` v4.
- Colchoneta rígida: el paciente queda sobre todo el espesor de la colchoneta (`table.mattress.thickness_mm`, 65 mm en Hemodinámica 1), no sobre el 60 % (39 mm) como si se comprimiera. La atenuación de la colchoneta no cambia (depende de su masa). `--espesor-colchoneta-mm` sigue cambiándolo en un cálculo. **Cambia los resultados**: la espalda queda 26 mm más lejos del foco.
- Perfiles, calibración de mesa: el «Cotejo Philips» de la altura se calcula como lectura de altura − y (lectura con la que el tablero está a la altura del isocentro; y es positiva si el isocentro queda bajo el tablero). Antes sumaba y: con la referencia corregida de Hemodinámica 1 (+155 mm) mostraba 1042 en vez de 732.
- Colocación del maniquí: vuelve el anclaje por los hombros. La parte superior de los hombros queda a `patient.shoulders_from_head_edge_mm` del borde de cabecera del tablero (400 mm en los perfiles distribuidos y por defecto; campo «Hombros al borde de cabecera» en Perfiles; `--distancia-hombros-mm` en un cálculo). Con los pies primero, los pies siguen en el borde. El apoyo en la colchoneta es ahora el punto más posterior de la **espalda** (±100 mm de la línea media, entre el ombligo y los hombros), no el de una franja de ±150 mm de todo el cuerpo, que en el ICRP AM caía en los glúteos. **Cambia los resultados** respecto a la cabeza en el borde (2018-09-18 con la altura corregida: 525 → 529 mGy con Hemodinámica 1).
- Perfiles de Hemodinámica 1 (`azurion_hemodinamica_1.json` y `azurion_hemodinamica_1_radimetrics.json`): corregida la referencia de altura de la mesa. Con la lectura de altura 732 el tablero está a la altura del isocentro y la lectura crece hacia arriba, así que con 887 el tablero queda 155 mm **por encima** del isocentro (`isocenter_on_table_mm[1]` pasa de −155 a +155). Antes se tomaba el isocentro 155 mm por encima del tablero, 310 mm más arriba. La posición del isocentro coincide ahora con la del programa de cálculo de referencia. **Cambia los resultados**: la piel queda más lejos del foco y la PSD baja (2018-09-18: de 905 a 525 mGy). Los perfiles locales y las copias de las salas deben corregirse igual.
- Colocación del maniquí ICRP: el vértice de la cabeza (extremo craneal de la malla) queda siempre alineado con el borde de cabecera del tablero (con los pies primero, los pies). Se retiran del perfil `patient.phantom_anchor`, `patient.head_from_head_edge_mm` y `patient.shoulders_from_head_edge_mm` (se ignoran si un perfil los trae) y la opción `--distancia-cabeza-mm`; para otra posición, «Mover paciente». **Cambia los resultados** de los perfiles que anclaban por los hombros (`azurion_hemodinamica_1_radimetrics.json`, hombros a 400 mm): el maniquí queda unos 11 cm (ICRP AM) o 17 cm (ICRP AF) más hacia la cabecera. Una TC sin registro en el tablero usa 400 mm cabecera–hombros por defecto (`--distancia-hombros-mm`).
- Visor 3D en la aplicación: «Descargar informe dosimétrico (PDF)» funciona (el visor se servía en un entorno aislado que bloqueaba las descargas y el enlace apuntaba a un archivo que la aplicación no sirve; si el caso no tiene PDF, se genera al pulsarlo). «Mover paciente» funciona en los procedimientos de sala: se rechazaba porque su perfil (la copia de la sala) está fuera de la carpeta del procedimiento.
- Salas: un procedimiento anterior a la fecha de vigencia de todas las configuraciones de la sala ya no queda en «revisar» («No hay una configuración de sala vigente para la fecha del procedimiento»): se calcula con la configuración más antigua. Si la única configuración empieza después de hoy, la sala la muestra como perfil activo.
- Salas: al guardar un perfil que usa una sala, la sala muestra un aviso «Se ha cambiado el perfil de esta sala» que se cierra con OK (con «Recalcularlos» si hay procedimientos calculados con la versión anterior). Sustituye al botón «Comprobar si el perfil ha cambiado», al aviso permanente de procedimientos desactualizados y a la pregunta al guardar el perfil. Registro de salas v5 (`salas.aviso_perfil`).
- Salas: al abrir la aplicación, cada sala recibe la versión actual de su perfil si se editó antes (p. ej. guardado cuando aún no existía la actualización al guardar, o sin cambios que volver a guardar). Botón «Comprobar si el perfil ha cambiado» en la sala.
- Salas: al guardar un perfil, las salas que lo usan pasan a su versión nueva (la copia de la sala se actualiza) y la aplicación ofrece recalcular los procedimientos calculados con la anterior. La página de la sala avisa de los que quedan por recalcular, con un botón. Se registra la huella del perfil con que se calculó cada procedimiento (registro v4). Los perfiles de las salas se toman primero de la biblioteca de la carpeta de casos abierta, también las versiones locales de los distribuidos.
- Salas: al importar se pueden elegir hasta 20 000 carpetas a la vez (antes 500). La petición de la vista previa admite hasta 8 MB (antes 64 KB, que con rutas largas de Windows limitaba a unas 400–600 carpetas) y el descarte de carpetas anidadas ya no compara todas con todas.
- Regla general para datos ausentes o imposibles del RDSR (`dermadose/entrada/huecos.py`, perfiles de investigación): distancias, ángulos, posición de mesa, campo, kVp, filtración y kerma se completan con, por orden, el valor común del evento anterior y el posterior, el evento válido más próximo en el tiempo del mismo plano (misma proyección si la hay), el perfil del equipo (no para la SID), el punto de referencia a 150 mm del isocentro (IEC 60601-2-43) o Ka,r = KAP / área, y el evento más próximo de otro plano. Todo queda en `original.recuperaciones`, en las suposiciones y en el informe PDF. Un evento sin kerma ni KAP se omite con aviso (su dosis no se incluye). Cambia el comportamiento anterior, que se detenía.
- SID nula o ausente sin vecinos de la misma proyección (angulación usada una sola vez): se toma la del evento válido del mismo plano más próximo en el tiempo (±3 eventos), con constancia en `sid_recovery`.
- SID nula o ausente en un evento: si los eventos próximos de la misma proyección no coinciden entre sí (el detector se movió) o solo hay uno, se toma la SID del más próximo en el tiempo, con constancia en la auditoría (`sid_recovery`, con el intervalo de valores vecinos) y en las suposiciones. La SID solo afecta al tamaño del campo en la piel.
- Eventos del RDSR con geometría inválida (p. ej. SID = 0) que no se pueden recuperar: si su kerma de referencia es despreciable (< 0,1 mGy o < 0,1 % del total) se omiten en vez de detener el cálculo. Quedan en `omitted_events` del resumen, en las suposiciones y en la valoración del informe PDF, con su Ka,r. Con kerma no despreciable se sigue deteniendo.
- Salas: «Seleccionar carpetas en Windows» permite elegir varias carpetas a la vez (arrastrando, o con Ctrl o Mayús) con el selector moderno de Windows, y las importa juntas. Con varias, un RDSR suelto en una de ellas toma el nombre de esa carpeta como identificador. Si el selector moderno falla, se abre el de una sola carpeta. También se pueden escribir varias rutas separadas por «;».
- Maniquíes pediátricos de la ICRP (Publicación 156): niño y niña de 0, 1, 5, 10 y 15 años, solo la piel, exportados con `herramientas/exportar_piel_mrcp.py` (que reproduce exactamente el adulto de la Publicación 145). Se eligen por edad con intervalos 0–0,5 · 0,5–3 · 3–7,5 · 7,5–12,5 · 12,5–18 años; sin edad conocida, adultos salvo talla < 150 cm o peso < 40 kg. Los intervalos de edad pasan a ser [mín, máx).
- Salas: importar es un solo paso (se elige la carpeta y se importa, sin «Revisar carpeta»). Más rápido: cada archivo de la exportación se descarta mirando solo su cabecera DICOM si no es un informe de dosis, en vez de leerlo entero.
- Salas: los repetidos se buscan solo en la misma sala. Importar en una sala un procedimiento que ya está en ella avisa en la vista previa; importarlo en otra sala no da error (si su identificador ya existe en otra sala, su carpeta se llama «<identificador> (<sala>)»). El registro pasa a la versión 3 (eventos por procedimiento).
- Salas: «Eliminar sala» borra la sala por completo (procedimientos, RDSR importados, resultados, configuraciones y su carpeta), tras escribir su nombre. «Archivar sala» sigue disponible.
- Salas: al abrir la aplicación se crean las carpetas de las salas existentes y se llevan a ellas los procedimientos importados antes; `_salas` (registro interno) queda oculta en Windows.
- Salas: carpeta fija `DermaDose/salas` (junto al programa, ignorada por Git), independiente de la carpeta de casos. Dentro, una carpeta por sala con su nombre y una por procedimiento con su identificador, más el registro `_salas` y su `dermadose.sqlite`. Resultados y la dosis acumulada juntan la base de la carpeta de casos y la de las salas. Las salas creadas antes dentro de una carpeta de casos no se trasladan.
- Salas: los procedimientos importados se guardan en `salas/<nombre de la sala>/<identificador>` dentro de la carpeta de trabajo, en lugar de en su raíz. La base, la dosis acumulada, los informes, el visor y la reconstrucción de la base los encuentran ahí; los ya importados siguen donde estaban.
- Salas: el identificador de cada procedimiento importado es el nombre de su carpeta en la exportación del PACS (o del archivo, si el RDSR está suelto en la raíz), y es también el nombre de la carpeta del caso. Si ese identificador ya existe (en la exportación, en otro procedimiento o como carpeta), el procedimiento queda «para revisar» con un aviso y no se importa. Los procedimientos importados antes conservan su carpeta `sala-<id>`.
- Dosis acumulada: se mantiene la agrupación por PatientID (clave seudónima `paciente_clave`), el identificador único del paciente en el hospital.
- Aplicación, entrega 5: visor de fase 1 incrustado con recálculo de posiciones por la cola de trabajos, informes de posición y comparación respecto al original, sin alterar los resultados originales ni registrar variantes en la base.
- Resultados: comparación de dos a cuatro casos, dosis acumulada por clave seudónima con ventana de días, distinción de superficies sumables y cota superior, y publicación de resultados auxiliares solo al completar el trabajo.

- Perfil: la mesa se ordena en tres bloques: `table.tabletop` {`thickness_mm`, `density_g_cm3`}, `table.mattress` {`thickness_mm`, `density_g_cm3`, `material`} y `table.transmission` (solo el `model`, y `t0`, `kvp`, `cu_mm` si se mide). Un perfil con el formato anterior da un error que explica el nuevo. Resultados idénticos.
- `table.transmission.density_g_cm3`: la densidad de la fibra de carbono del tablero se escribe en el perfil (antes fija en 1,78 g/cm³; obligatoria con el modelo `chr`).
- `table.mattress_mm` es un único valor, el espesor de la colchoneta sin carga. El espesor bajo el paciente ya no se escribe: el programa lo calcula al colocar al paciente (60 % del libre).
- Se elimina el modelo de transmisión de mesa `chr_campo` y el campo `table.transmission.field_area_cm2`. Quedan `chr` y `delorenzo`.
- Perfiles: se elimina la herencia (`extends`). Cada perfil es completo e independiente y nunca toma datos de otro perfil ni del genérico; si falta un campo necesario, el programa se detiene y dice cuál. Un perfil con `extends` da un error que explica cómo quitarlo. Se quitan también las notas `_instrucciones` de los perfiles (la guía sigue en `plantilla_equipo.json` y `docs/perfil_equipo.md`).
- Perfiles: se quitan `source_to_isocenter_mm` y `source_to_detector_mm`. Las distancias se leen de cada evento del RDSR; en el perfil quedan como opcionales para equipos cuyos RDSR no las traigan. Si un evento no la trae y el perfil tampoco, el cálculo se detiene y dice qué falta. Resultados idénticos (PSD del ejemplo 0,453 Gy).

## 1.3.0 · diciembre de 2026

- Dosis acumulada de un paciente en todos sus procedimientos (`python -m dermadose.acumulado`): reúne con la base SQLite todo el histórico del paciente (con `--dias`, solo una ventana) y suma los mapas cara a cara si comparten superficie; si no, da la suma de las PSD como cota superior.
- Si el paciente ya tiene procedimientos registrados, el informe dosimétrico lo documenta: «Procedimientos previos» en la hoja 1 y una hoja 3 nueva, «Dosis acumulada del paciente», antes del anexo (solo si hay varios procedimientos), con la tabla de procedimientos, la dosis total y el mapa de la suma. El visor sigue mostrando solo el procedimiento calculado.
- La base guarda una clave seudónima del paciente (nunca el identificador) y la incertidumbre de la PSD (`auditoria/incertidumbre.json`; no aparece en el informe). Las bases anteriores se actualizan solas al abrirlas.
- Visor interactivo: tras «Recalcular» se cambian las dosis sin recargar la página (se mantienen la cámara y las opciones).

## 1.2.3 · diciembre de 2026

- Visor interactivo: se abre siempre en la posición original del caso (la que da el perfil), no en la última posición de prueba. Si el caso se vuelve a calcular, las posiciones de prueba anteriores salen de la lista. El desplazamiento nunca se escribe en el perfil del equipo ni en el caso; solo en la auditoría de cada posición de prueba.
- Modo de edición: la malla 3D ya no se mueve al desplazar al paciente (antes podía quedar en azul, el color por defecto de Plotly); el desplazamiento se ve solo en la vista desde arriba y se aplica al recalcular.
- El maniquí y las dosis se dibujan como antes de la 1.2.2: un color por cara con la misma paleta (comprobado cara a cara). Se mantienen la expansión de los mapas por evento al usarlos y el no reenviar la malla cuando solo cambian los colores.

## 1.2.2 · diciembre de 2026

- Visor 3D mucho más ligero con mallas grandes (460 000 triángulos en el maniquí AM):
  - Los mapas de dosis de cada evento se expanden solo al usarlos (y se guardan los cuatro últimos), en lugar de los cien a la vez al cargar: la memoria del visor baja de 431 a 101 MB.
  - Al cambiar la escala de color, el modo o cualquier opción de color, la malla ya no se reenvía a Plotly: solo un vector numérico de dosis por cara con una escala de color (intensidad por cara), en lugar de un color en texto para cada triángulo. La geometría solo se reenvía si cambian las caras visibles o la posición del paciente.
  - La figura inicial ya no lleva un color por cara (el visor la colorea al arrancar).

## 1.2.1 · diciembre de 2026

- Visor interactivo más fluido: al mover al paciente, la vista desde arriba sigue al ratón y el 3D solo se actualiza al soltarlo (o 350 ms después del último cambio en las casillas), moviendo los vértices sin recalcular colores. La silueta se calcula al abrir el modo de edición por primera vez.
- Recálculo más rápido (unos 30 s en lugar de 45 s con el maniquí AM): las posiciones de prueba se calculan con `--rapido`, sin figuras PNG ni informe PDF. El informe se genera al pedirlo desde el visor, y «Descargar informe» funciona también desde el visor interactivo.
- Botón «Mover paciente» en la cabecera, junto a «Descargar informe», con los colores del visor.

## 1.2.0 · diciembre de 2026

- Visor interactivo: el panel de posición pasa a un modo de edición que se abre con el botón «Mover paciente». En él se ven el tablero y la colchoneta en 3D, y una vista desde arriba del tablero con la silueta del paciente y la PSD, donde se hace clic en el paciente y se arrastra para desplazarlo o girarlo; los milímetros y grados se ven en directo y el paciente se mueve también en la vista 3D. Tras recalcular, el visor vuelve en modo de edición.
- `EJECUTAR_EJEMPLO.bat` abre directamente el visor interactivo; se retira `EJECUTAR_VISOR_INTERACTIVO.bat`.
- Visor 3D: `window.dermadoseViewer` y la transformación opcional `window.dermadosePlace` permiten al modo de edición redibujar la malla desplazada sin cambiar las dosis.

## 1.1.0 · diciembre de 2026

- Visor 3D interactivo con recálculo (`--visor-interactivo`): un servidor local, solo con la biblioteca estándar, abre el visor con un panel para desplazar al paciente sobre el tablero (lateral, longitudinal y giro alrededor del eje vertical), dibuja el tablero y la colchoneta, y repite el cálculo completo en la nueva posición. Cada posición se guarda como variante en `resultados/posiciones/` con su desplazamiento en la auditoría; las variantes no se registran en la base SQLite ([docs/visor_interactivo.md](docs/visor_interactivo.md)).
- Desplazamiento manual del paciente en el motor (`patient.ct_registration.manual_offset`; en la línea de órdenes, `--desplazamiento-lateral-mm`, `--desplazamiento-longitudinal-mm` y `--giro-deg`). Se aplica después de estimar la referencia de la sala, para que el isocentro no siga al paciente. Sin desplazamiento, el cálculo es idéntico (453,15 mGy con el maniquí AM); 5 cm cambian la PSD un 1–2 %.
- `--salida` (carpeta de resultados) y `--sin-base` (no registrar en la base SQLite).
- Visor 3D: la piel con dosis por debajo del mínimo de la escala de color se ve sin color, y se retiran los planos de corte móviles.

## 1.0.1 · diciembre de 2026

- Perfiles independientes: cada perfil de `equipos/` es completo y no hereda de ningún otro (`"extends": "none"`). El que emula Radimetrics deja de heredar del perfil de la sala y lleva todos sus datos; un cambio en uno ya no pasa al otro. Antes, copiado a la carpeta de un caso, se detenía con «no existe el perfil base».
- El ejemplo trae copias completas de los dos perfiles (`equipo_azurion.json` y `equipo_azurion_radimetrics.json`); `EJECUTAR_EJEMPLO.bat` pregunta cuál usar.
- Si un perfil hereda de otro que no se encuentra, el mensaje lo explica y pide copiar el perfil entero.
- Sin cambios en el cálculo: los perfiles compilan a la misma configuración que antes.

## 1.0.0 · diciembre de 2026

Primera versión estable. Recoge todo lo desarrollado hasta la 0.22.0 sin cambios en el cálculo: los resultados son idénticos a los de la 0.22.0.

- Cálculo de la dosis de entrada en piel sobre una superficie 3D a partir del RDSR: inverso del cuadrado, transmisión de la mesa y la colchoneta según la calidad del haz y el ángulo (modelos CHR, DeLorenzo y combinado), factores B y f espectrales calculados con SpekPy para cada tubo, núcleo de retrodispersión opcional.
- Superficie del paciente: malla de su TC (módulo DermaDose Surface para 3D Slicer, con registro TC–tablero) o maniquíes de malla de la ICRP (AM y AF), elegidos por el sexo del paciente.
- Perfil de equipo en JSON que caracteriza cada sala: geometría y referencia de la mesa, haz (ánodo y CHR medidas), calibración, mesa y colchoneta, colocación del paciente.
- Salidas: mapa de dosis, PSD puntual y en 1 cm², histograma dosis-área, informe PDF, visor 3D opcional, trazabilidad completa y base SQLite común a todos los casos.
- Perfiles distribuidos: genérico, Azurion de Hemodinámica 1 y su emulación de Radimetrics. El perfil de la sala, su emulación y la plantilla escriben todas las opciones implementadas (modelo de transmisión y su anclaje, densidad y material de la colchoneta, área de referencia de `chr_campo`, anclaje y colocación del maniquí, factores de superficie, respaldo de aluminio y núcleo de retrodispersión con sus parámetros), con el valor que ya usaban (el genérico declara además el modelo, el anclaje y el núcleo): los resultados no cambian (caso TC de demostración: 479,05 mGy; con el núcleo, 456,2 mGy).
- `--dispersion-fuera-campo` enciende el núcleo aunque el perfil lo declare como objeto con `"enabled": false`, y conserva sus opciones.

## 0.22.0 · diciembre de 2026

- Perfil del Azurion (`equipos/azurion_hemodinamica_1.json`): la transmisión de mesa y colchoneta deja de anclarse en T0 = 0,80 a 70 kV y 0,4 mm Cu y se calcula con el modelo `chr` a partir de 4 mm de carbono macizo (1,78 g/cm³) y la colchoneta de 65 mm de poliuretano (0,05 g/cm³, supuesta), para cada calidad del haz: T0 = 0,77 a 60 kV sin Cu, 0,816 a 70 kV con 0,4 mm Cu y 0,84 a 120 kV con 0,9 mm Cu. El espesor de 4 mm también es el de la mesa en la geometría. La colchoneta bajo carga sigue en 39 mm (40 % de compresión, supuesta).
- Nuevo perfil `equipos/azurion_hemodinamica_1_radimetrics.json` para comparar DermaDose con el módulo de dosis máxima en piel de Radimetrics (Bayer) en el Azurion. Sigue el documento técnico de Bayer (G.COM.RI.11.2016.0815, 2016) con la configuración de Radimetrics de la sala (hoja «Calibración Radimetrics» de Caracterizacion_Azurion.xlsx): mesa de fibra de carbono (1,78 g/cm³) con T = exp(−μ(CHR)·ρ·d) y d = espesor/cos θ, sin colchoneta (ni atenuación ni espesor bajo el paciente), maniquí apoyado en el tablero con la parte superior de los hombros a 400 mm de la cabecera y sin factor de calibración del Ka,r. Hereda del perfil de la sala el haz (mismas CHR que la tabla de Radimetrics) y la geometría de la mesa. Sin núcleo de dispersión.
- Espesor de carbono del perfil: 5 mm (≈1 mm Al a 100 kVp y CHR 3,6 mm Al; T = 0,82–0,85), que también se configurará en Radimetrics, tanto para la atenuación como para la geometría de la mesa, porque Radimetrics usa un único espesor. En el caso del maniquí la geometría de 5 mm no cambia el mapa: ningún rayo que llega a la piel roza el canto de la mesa. Los 30 mm de la hoja son el grosor físico del tablero en sándwich: como carbono macizo darían T = 0,31–0,39, muy por debajo de cualquier tablero comercial (0,3–1 mm Al) y de la T0 = 0,80 medida con mesa y colchoneta.
- Con `table.transmission.thickness_mm`, ese espesor es también el de la mesa en la geometría (qué rayos la cruzan), en lugar del tercer valor de `table.size_mm`. Con `t0` la geometría sigue usando `size_mm`.
- `patient.phantom_anchor` en el perfil: `"head"` (por defecto, vértice de la cabeza en el borde de cabecera) o `"shoulders"` (parte superior de los hombros a `shoulders_from_head_edge_mm` del borde, como la opción «shoulder to table head distance» de Radimetrics). Con los pies primero se mantiene el anclaje por los pies.
- Caso del maniquí ICRP AM (RDSR anonimizado de 99 eventos, Ka,r 538 mGy): PSD 442 mGy con el perfil de la sala y 546 mGy con el de Radimetrics (195 mGy con 30 mm de carbono). La emulación da más dosis porque el maniquí se apoya en el tablero, sin los 39 mm de colchoneta, y queda más cerca del foco, y porque 5 mm de carbono transmiten algo más (0,82–0,85) que la T0 = 0,80 medida con la colchoneta.

## 0.21.0 · diciembre de 2026

- Resultados compactos y organizados (`docs/resultados.md`): en `resultados/` quedan el informe PDF, `resumen.json`, `eventos.csv` (ahora con la dosis de cada evento en el punto de la PSD), `histograma_dosis_area.csv` y `mapa_dosis.npz`; las figuras en `figuras/` y la trazabilidad en `auditoria/` (`resultados.json.gz` comprimido y los JSON de configuración, selección y diagnóstico). El mapa se guarda en float32 y, con malla, solo con vértices y caras; ya no se guardan los mapas de cada evento. Caso real con TC: de 107 MB a 5,7 MB.
- El visor 3D interactivo solo se genera con `--visor` (en `dermadose.caso` y `dermadose.lote`); `--open-viewer` lo genera y lo abre. La demostración lo sigue generando.
- Base SQLite común (`dermadose.sqlite` en la carpeta de los casos, o `--base`): tablas `casos`, `eventos` y `hda` y vista `v_seguimiento`; cada caso se añade o sustituye al terminar. `python -m dermadose.base CARPETA [--compactar] [--csv]` la reconstruye, pasa los casos antiguos a la organización nueva y exporta CSV.
- Las lecturas (informe, validación de mapas, comparación de maniquíes) aceptan la organización nueva y la anterior.

## 0.20.0 · diciembre de 2026

- Maniquíes de la ICRP en lugar del XCAT: superficie de piel de los adultos de referencia de la Publicación 145 (`icrp145_am.stl`, `icrp145_af.stl`, en mm y LPS, con su JSON y `ICRP_LEEME.txt`). Con `--mesh icrp` (u opción 1 del modo interactivo) se elige por el sexo del RDSR o de `datos_informe.json`: hombre → AM, mujer → AF; sin sexo, AM con aviso. El modo interactivo solo ofrece «1 = Maniquí ICRP, 2 = malla propia de la carpeta». El XCAT sigue en el paquete solo para pruebas y la demostración (`--mesh xcat` en la línea de órdenes) y no entra en el catálogo.
- Colocación de los maniquíes: extremo que entra primero (la cabeza, o los pies con el paciente con los pies primero) en el borde de cabecera del tablero, centrado lateralmente y apoyado en la colchoneta por el punto más posterior del tronco (±150 mm de la línea media; los brazos no sostienen el cuerpo). Nuevo `patient.head_from_head_edge_mm` en el perfil y `--distancia-cabeza-mm` para separar la cabeza del borde. La comprobación de apoyo usa la misma franja.
- Las mallas ICRP se distribuyen ya subdivididas (aristas ≤ 5 mm; AM 459 906 caras, AF 404 836; unos 4 mm² por triángulo), para no subdividir en cada cálculo. Área y volumen se conservan; el JSON registra la malla original y el método.
- Visibilidad: el test proyectivo ya no se desactiva por triángulos lejanos de una malla de cuerpo entero. Se descartan los triángulos más lejos del foco que cualquier punto irradiado y los que cortan el plano focal fuera del cono del haz (no pueden ocultar ningún punto); antes, con la malla ICRP subdividida, un evento podía caer en el trazador de rayos de referencia y tardar minutos. En el evento afectado ambos métodos dan los mismos puntos visibles.
- Caso del maniquí (RDSR anonimizado de 99 eventos): PSD 421 mGy con el ICRP AF y 442 mGy con el AM (mallas subdivididas) (458 mGy con el XCAT colocado por los hombros).

## 0.19.0 · diciembre de 2026

- Tres modelos de transmisión de mesa y colchoneta, a elegir en el perfil con `table.transmission.model`:
  - `chr` (por defecto, el de versiones anteriores): atenuación exponencial en fibra de carbono según la CHR del haz y el camino 1/cos θ, anclada en T0.
  - `delorenzo`: ajuste empírico de haz ancho de DeLorenzo et al. (Med Phys 2018), en la parametrización de SkinDose2D, función de kV, Cu, área del campo en la piel (constante desde 580 cm²) y ángulo. El término angular se mantiene en su valor de 80° más allá, en lugar de saltar a 1 como en SkinDose2D.
  - `chr_campo`: el modelo `chr` multiplicado por el factor de área de DeLorenzo normalizado al área con la que se midió T0 (`field_area_cm2`, 300 cm² si falta).
- Perfil genérico (equipo sin caracterizar): 3,1 mm de Al fijo en lugar de 2,5. Es un valor central entre los equipos con CHR publicadas o medidas (≈3,1 mm Siemens Artis Zee y Canon Infinix; ≈4,3 mm GE Innova y Philips Azurion), está por encima del mínimo de la norma (2,5 mm) y es la única familia de la tabla 3 de Benmakhlouf con todos los filtros de cobre (0–0,9 mm). El error en C = B·f por elegir mal el Al es ≲2 % sin cobre y <0,5 % con cobre.
- `dosimetry.aluminium_fallback: "nearest_family"` (por defecto en el perfil genérico): con la tabla de Benmakhlouf, si el Al fijo más el que declara el RDSR (p. ej. 1 mm con cada filtro de Cu en Philips) cae en una familia que no cubre el cobre del evento, se usa la familia más próxima que sí lo cubre, y queda en la auditoría del evento, en lugar de rechazarlo. Con el perfil genérico, los 16 casos del Azurion de Gañán Mora et al. se calculan (antes se rechazaban 15): media −2,5 %; los 27 casos, −2,8 % (RMS 4,5 %).
- En los 27 casos de Gañán Mora et al. (2024), con los demás factores iguales, el RMS de la diferencia es 4,4 % (DeLorenzo), 4,3 % (CHR) y 4,1 % (combinado); anclados en el caso base de cada equipo, 3,3 %, 3,8 % y 3,3 %. El perfil del Azurion sigue con `chr`.

## 0.18.1 · diciembre de 2026

- Perfil del Azurion: vuelve a la transmisión conjunta de mesa y colchoneta, T0 = 0,80 a 70 kV y 0,4 mm Cu, como hasta la 0.17.0. Separar tablero y colchoneta con valores supuestos empeoraba la concordancia con las 27 medidas de Gañán Mora et al. (2024), hechas con la cámara sobre la mesa y la colchoneta: diferencia media −2,3 % y RMS 4,3 % con T0 = 0,80, frente a −3,9 % y 5,3 % con 5 mm de carbono más la colchoneta (−6,6 % en el Azurion con 6 mm). El modelo de tablero y colchoneta (`thickness_mm`, `mattress_density_g_cm3`) sigue disponible para cuando haya datos medidos de la mesa.
- El núcleo de retrodispersión sigue desactivado por defecto (`dosimetry.scatter_kernel: false`; se activa con `--dispersion-fuera-campo`).

## 0.18.0 · diciembre de 2026

- Transmisión de la mesa a partir del espesor de carbono: `table.transmission.thickness_mm` en el perfil simplificado. T0 deja de suponerse y sale del modelo de la CHR para cada kV, filtro y ángulo. Si el perfil da `thickness_mm`, prevalece sobre un `t0` heredado.
- Colchoneta: con `thickness_mm` se añade su atenuación con la misma ley, en poliuretano (composición de NIST, μ/ρ de H, C, N y O por la regla de Bragg), con el espesor sin comprimir (`mattress_mm.free`) y la densidad sin comprimir (`mattress_density_g_cm3`, 0,05 g/cm³ si falta). Al tumbarse el paciente la espuma se comprime, pero su masa por unidad de área se conserva, así que la atenuación no cambia; el espesor bajo carga sigue sirviendo solo para colocar la piel. Con `t0` no se añade, porque una T0 medida ya la incluye (se rechaza declararla aparte).
- Perfil del Azurion: 6 mm de carbono (supuesto) y colchoneta de 65 mm a 0,05 g/cm³ (supuesta). A 70 kV y 0,4 mm Cu, tablero 0,815 × colchoneta 0,935 = 0,762 (antes, 0,80 supuesta). En el caso real con TC la PSD pasa de 468 a 442 mGy (−5,6 %).

## 0.17.0 · diciembre de 2026

- Datos del paciente: edad, sexo, peso y talla se leen del RDSR (cabecera DICOM y plantilla TID 10030) y de `datos_informe.json` (campos nuevos `peso` en kg y `talla` en cm), que prevalece porque los RDSR anonimizados suelen venir sin ellos. Cada valor guarda su origen en `seleccion_entrada.json` (`patient`). El informe muestra el peso junto al sexo y la edad.
- Elección del maniquí antropomórfico según el paciente: `--mesh auto` (u opción 3 del modo interactivo). Se buscan maniquíes (STL + JSON con anclaje de hombros y bloque `maniqui`: sexo, intervalo de edad, peso y talla) en `dermadose/data`, en `--maniquies CARPETA` y en `DERMADOSE_MANIQUIES`; se elige por edad, después por sexo y por último el más próximo en peso y talla. La elección, sus criterios y los avisos quedan en `seleccion_entrada.json` (`phantom_selection`). Véase `docs/maniquies.md`.
- Mesa inclinada o girada (DCM 113754–113756, 128763–128765): ya no detiene el cálculo. Se calcula con el tablero nivelado y sin giro y se avisa en la consola, en `rdsr_warnings` y en las hipótesis de `resultados.json`, con el número de eventos afectados y el ángulo máximo. Un movimiento de la mesa durante la exposición sigue deteniéndolo.

## 0.16.2 · diciembre de 2026

- Anexo del informe: comparación con los niveles de referencia para diagnóstico (NRD) españoles de cardiología intervencionista de adultos (Sánchez et al., Phys Med 2020): PKA, Ka,r, tiempo de fluoroscopia e imágenes adquiridas frente al NRD de coronariografía (39 Gy·cm², 530 mGy, 6,7 min, 760 imágenes) o de ICP (78 Gy·cm², 1300 mGy, 15 min, 1300 imágenes). Solo aparece cuando el tipo de procedimiento se reconoce (`procedimiento` o `nrd` en `datos_informe.json`, `--procedimiento`, o la descripción del estudio en el RDSR); la referencia se añade entonces a la lista.

## 0.16.1 · diciembre de 2026

- Informe PDF con maniquí: los mapas de la piel salían moteados porque cada cara de la malla se dibujaba con un solo punto, y las caras del maniquí miden unos 120 mm² de mediana. Ahora cada cara se rellena con varios puntos según su área. En las mallas finas del TC no cambia nada.
- Con una malla de cuerpo entero, las vistas se recortan en altura alrededor de la piel irradiada, para que el tronco no quede pequeño.
- Equipos biplano: los totales del RDSR (PKA, Ka,r, imágenes) se suman entre los dos planos; antes solo se leía el primero. Los tiempos se toman del plano con más tiempo.
- El informe pasa a tres hojas. La tercera tiene la tabla de efectos tisulares esperables por intervalo de dosis pico (Balter et al., Radiology 2010), con la fila del caso sombreada, y las referencias; la hoja 2 recupera el tamaño de las figuras.
- Hoja resumen: «Peak Skin Dose (PSD)» encabeza la estimación dosimétrica, con el valor en cuerpo mayor, y los indicadores registrados van en negrita.
- Referencias: SERAM-SEPR (2012), SEFM-SEPR (2020) y Balter et al. (2010), en formato abreviado y en un bloque discreto al pie de la hoja 3.
- Mapas: las isodosis de 2 y 3 Gy son líneas nítidas con halo blanco (continua y discontinua) sobre un mapa suavizado unos 3 mm, en lugar del rayado, que se veía emborronado. Los pies de figura solo nombran las isodosis que se alcanzan.
- Valoración basada en las recomendaciones de la SERAM y la SEPR (2012, textos para los consentimientos informados) y de la SEFM y la SEPR (2020, sistemas de registro de dosis): con PSD ≥ 3 Gy, dejar constancia en la historia clínica, informar al paciente y comunicarlo al médico responsable para valorar su inclusión en un protocolo de seguimiento, con revisión de la zona a las 2-3 semanas si se indica; con PSD ≥ 2 Gy, tener en cuenta los procedimientos sobre la misma zona en los 6 meses anteriores. Por debajo de 2 Gy ya no dice «no procede seguimiento». La nota de los niveles de seguimiento cita también a la SERAM y la SEPR.
- Se quita el campo «Servicio» de la hoja resumen (y `--servicio`, `servicio` en `datos_informe.json` y el campo `device.service` de los perfiles).
- Visor 3D: botón «Descargar informe dosimétrico (PDF)» en la cabecera. El PDF va incrustado en el HTML, que sigue siendo autónomo; `python -m dermadose.informe` lo actualiza al rehacer el informe.
- Un perfil antiguo con `device.service` sigue siendo válido: el campo se ignora.
- Un `datos_informe.json` mal escrito ya no impide el informe: se avisa y se genera sin esos datos.

## 0.16.0 · diciembre de 2026

### Informe dosimétrico en PDF de cada caso

- Al terminar el cálculo de un caso (`python -m dermadose.caso`, `lote` o `run`) se escribe `resultados/informe_dosimetrico.pdf`, A4, dos hojas, con el contenido que piden registrar la ICRP (Publicación 85), la SIR (Miller et al., 2012), el OIEA (2022) y el RD 601/2019:
  - **Hoja resumen:** 1) identificación del procedimiento (paciente, fecha y hora de inicio, tipo, región anatómica, servicio y profesional responsable, del RDSR y del perfil); 2) equipo (fabricante y modelo, sala); 3) indicadores registrados por el equipo (PKA y Ka,r con su reparto escopia/adquisición, tiempo de fluoroscopia, imágenes adquiridas y series de adquisición) frente a los niveles de seguimiento del OIEA; 4) estimación dosimétrica (PSD, PSD en 1 cm², localización anatómica de la PSD respecto a la línea media y a la línea de los hombros, superficies y mapa posterior) y una valoración.
  - **Informe dosimétrico:** vistas posterior y oblicuas, histograma dosis-área, evolución del Ka,r con las series de adquisición marcadas y una tira con cada evento y su duración y métricas de superficie.
  - Misma escala de color que el visor HTML (verde, amarillo, naranja, rojo); las isodosis de 2 y 3 Gy se dibujan con línea continua y discontinua.
  - El seguimiento clínico se recomienda a partir de una PSD de 3 Gy; entre 2 y 3 Gy se aconseja dejar constancia en la historia clínica.
- `python -m dermadose.informe RESULTADOS [--rdsr] [--centro] [--procedimiento] [--servicio] [--medico] [--salida]` rehace el informe de un caso ya calculado y completa lo que el RDSR no trae.
- Nuevos campos opcionales del perfil `device.institution` (cabecera del informe) y `device.service` (servicio clínico).
- `datos_informe.json` en la carpeta del caso (plantilla en `docs/datos_informe.json`) completa lo que el RDSR no trae: paciente, sexo, edad, procedimiento, región, servicio, médico, sala y centro. Un campo desconocido detiene el informe con un aviso, no el cálculo.
- Un fallo al generar el PDF no detiene el cálculo: se avisa y el resto de resultados se guardan igual.

## 0.15.0 · diciembre de 2026

Reorganización del repositorio. Los cálculos no cambian: el caso TC da los mismos mapas bit a bit y la verificación con las 27 irradiaciones de Gañán Mora et al. los mismos valores que 0.14.0.

### El paquete se llama `dermadose`

El paquete se instalaba como `dermadose` pero se importaba como `skindose_verifier`. Ahora es `dermadose` en los dos sitios, y el código se agrupa por función:

| Carpeta | Contenido |
|---|---|
| `dermadose/entrada/` | RDSR, datos ausentes, punto de referencia, perfil de equipo y configuración interna |
| `dermadose/haz/` | factores B y f, tablas espectrales, caracterización del haz, transmisión de la mesa y núcleo |
| `dermadose/geometria/` | haz y primera entrada, trazado de rayos, sistemas de referencia, colocación y calibración de la mesa |
| `dermadose/calculo/` | motor de dosis y métricas |
| `dermadose/salida/` | informes, mapas y visor 3D |
| `dermadose/estudios/` | validación, sensibilidad, incertidumbre, convergencia, rendimiento y casos sintéticos |

Órdenes nuevas (las antiguas `python -m skindose_verifier...` desaparecen):

| Antes | Ahora |
|---|---|
| `python -m skindose_verifier` | `python -m dermadose` (y el ejecutable `dermadose`; `skindose` se retira) |
| `python -m skindose_verifier.example_runner CASO` | `python -m dermadose.caso CASO` |
| `python -m skindose_verifier.batch_runner` | `python -m dermadose.lote` |
| `python -m skindose_verifier.profile PERFIL` | `python -m dermadose.perfil PERFIL` |
| `python -m skindose_verifier.table_calibration` | `python -m dermadose.calibrar_mesa` |
| `python -m skindose_verifier.table_attenuation` | `python -m dermadose.haz.table_attenuation` |
| `python -m skindose_verifier.mesh_convergence` | `python -m dermadose.estudios.mesh_convergence` |

Quien tenga instalada una versión anterior debe reinstalar (`python -m pip install -e .`).

### Perfiles de equipo en `equipos/`

- `equipos/azurion_hemodinamica_1.json` (antes `config/perfil_azurion_hemodinamica_1.json`).
- `equipos/plantilla_equipo.json`: plantilla para una sala nueva, con todos los campos a su valor por defecto y una nota `_ayuda` en cada bloque.
- El perfil admite `null` (equivale a no escribir el campo) y claves que empiezan por `_` dentro de los bloques (notas que se ignoran). Antes, una nota dentro de un bloque detenía el programa.
- `examples/ejemplo/equipo_azurion.json` hereda ahora del perfil de Hemodinámica 1 en vez de repetir un perfil en formato interno.
- Los perfiles en formato interno (`azurion_benmakhlouf_spekpy.json`, `benmakhlouf_tabulado.json`, `factores_sinteticos.json`, `equipo_benmakhlouf_investigacion.json`) pasan a `tests/data/equipos_internos/`: siguen funcionando y sirven de ejemplo de `docs/configuracion.md`. Un perfil interno que apunte a las tablas con la ruta antigua `skindose_verifier/data/...` las sigue encontrando.

### Retirado

- `azurion.py` y `azurion_qc.py`: ningún módulo los usaba; la caracterización del haz de 0.14.0 los sustituye.
- Tablas `derived_azurion_qc_conditional`, salida de `azurion_qc.py` que ningún perfil usaba.

## 0.14.0 · diciembre de 2026

### Caracterización del haz de una sala a partir del ángulo del ánodo y de CHR medidas

- `beam.fixed_filtration_mm_al` pasa a ser opcional. Si el perfil trae `beam.hvl_measured` y no declara el aluminio fijo, el programa lo ajusta: busca el aluminio con el que SpekPy, con el ángulo declarado, reproduce las CHR medidas sin Cu, con el mismo peso para cada tensión. Las CHR con Cu no entran en el ajuste y lo comprueban: más del 5 % de diferencia da un aviso y más del 10 % detiene el cálculo. El ángulo no se ajusta y debe declararse.
- Si ninguna tabla del paquete tiene ese ángulo y ese aluminio, se calculan las tablas de B y f del tubo (ec. 13 de Benmakhlouf, la misma rejilla que las del Azurion) y se guardan en `~/.dermadose/tablas_espectrales` (o `DERMADOSE_CACHE`), identificadas por un resumen del ángulo, el aluminio, la rejilla y la versión de SpekPy. Solo se calculan la primera vez. Un perfil con CHR y sin aluminio usa por defecto estas tablas (`dosimetry.surface_factors = "spectral"`).
- `resultados.json` añade `beam_characterization`: origen del aluminio, ángulo y su fuente, cada CHR con su papel y su residuo, carpeta y huella de las tablas. `beam.anode_angle_deg` sin `source` aparece entre los datos supuestos.
- `python -m skindose_verifier.profile PERFIL --caracterizar [--salida] [--tablas]`: ajusta, genera las tablas, muestra la comparación con cada CHR y escribe una copia del perfil con el aluminio ajustado y su procedencia; con `--tablas`, copia las tablas junto al perfil y las declara en `beam.spectral_dataset`. Sin SpekPy explica las alternativas.
- Lo que falte nunca detiene el cálculo: sin ángulo del ánodo, sin SpekPy, con `surface_factors = "benmakhlouf_2011"` o con CHR que no se reproducen, los factores son los de la tabla 3 de Benmakhlouf y el aluminio fijo se estima con las CHR de esa misma tabla (2,5–5,1 mm, interpolando entre familias); si tampoco se puede, se usa 2,5 mm supuesto. Un aviso dice por qué y anticipa los filtros de Cu que la tabla 3 no cubre con ese aluminio. `--caracterizar` sigue exigiendo el ángulo y SpekPy.
- El perfil del Azurion de Hemodinámica 1 no cambia: declara su aluminio y usa las tablas del paquete.
- Documentación: «Caracterizar el haz de una sala» y «Qué medir» en `docs/perfil_equipo.md`.

## 0.13.2 · diciembre de 2026

Auditoría y limpieza. Los mapas de dosis no cambian: el caso TC da los mismos arrays bit a bit que 0.13.1.

### Fallo corregido

- `python -m skindose_verifier.spectral build` escribía `derived_clinical.csv` vacío: desde 0.5.3 la cabecera y las filas habían quedado dentro de un comentario. La escritura vive ahora en `_csv_bytes`, y una prueba comprueba que reproduce byte a byte las cuatro tablas derivadas que se distribuyen.

### Retirado

- `allow_historical_factor_fallback`: ya no sustituye k_BS y k_f por los factores sintéticos cuando un evento queda fuera del dominio de Benmakhlouf; el cálculo se detiene con el motivo. Desaparecen `factor_source`, `audit.effective_factor_source` y `audit.factor_fallback_reason` de los resultados.
- `allow_synthetic_device_override`: el programa solo comprobaba que fuera booleano y no lo usaba. Ahora aparece en `configuration_warnings` como clave no utilizada.
- `research_policy.invalid_distance_policy` de los perfiles del Azurion: ningún código lo leía.
- `skindose_verifier.azurion` ya no reexporta `prepare_events`; se importa de `skindose_verifier.research_policy`.
- El lanzador ya no borra `colocacion_malla.html`, un informe de versiones anteriores a 0.7.
- Campos internos sin uso: `SkinSurface.axis_labels` y `Projection.patient_translation_mm`.
- Imports y variables sin uso en `cli`, `convergence`, `irp`, `azurion` y en las pruebas.

## 0.13.1 · diciembre de 2026

- Isodosis sin contorno blanco: las curvas de `mapa_3d.png` y del visor 3D son ahora líneas oscuras simples (azul, negro y morado para 25, 50 y 75 %), sin el halo que las rodeaba. En el visor, cada nivel es una sola traza.
- El lanzador del ejemplo ya no pregunta el espesor de la colchoneta. Lo toma del perfil del equipo (`table.mattress_mm.loaded`; si solo está `free`, se estima como el 60 %), y `--espesor-colchoneta-mm` sigue sirviendo para cambiarlo en una ejecución. Si el perfil no lo trae, el cálculo se detiene y dice qué clave añadir.

## 0.13.0 · diciembre de 2026

### Retrodispersión en los bordes y fuera del campo (opcional)

- Nueva opción `scatter_kernel` (configuración interna) y `dosimetry.scatter_kernel` (perfil), desactivada por defecto. Con ella la dosis en piel es k_f·(P + S), donde S convoluciona el kerma incidente con un núcleo exp(−r/λ)/r. Baja la dosis hacia los bordes y esquinas del campo, la extiende a la piel vecina y la suma donde los campos se tocan.
- El núcleo se calibra con las tablas que ya se usan: λ se ajusta, para cada calidad de haz, a la curva k_BS(lado) de Benmakhlouf 2011 o de las tablas derivadas con SpekPy, y la amplitud se fija para que el centro del campo del evento reciba el k_BS de la tabla. k_f se aplica igual que antes. Esta forma reproduce las 991 curvas del paquete con un error máximo del 0,44 %.
- Sobre agua plana (10 × 10 cm, 80 kV, 0,3 mm Cu): el centro queda a 0,15 % del cálculo sin núcleo, el borde baja un 12–14 %, y fuera del campo quedan un 6 % a 2 cm y un 1,4 % a 6 cm de la dosis central. La forma en el borde y fuera del campo está pendiente de verificar con Monte Carlo o película.
- Resultados: `summary.scatter_kernel`, `events[i].scatter_kernel_per_sample`, `scatter_over_primary` en los intervalos de factores, una hipótesis más en `assumptions` y una componente sin cuantificar en `uncertainty`.
- `--dispersion-fuera-campo` en el lanzador del ejemplo y en el lote. Documentación: `docs/dispersion_fuera_campo.md`.

## 0.12.0 · diciembre de 2026

### Datos que faltan en el RDSR

- Si falta la distancia foco–punto de referencia (113737), se toma de la definición del punto de referencia que declara el propio RDSR (113780, en el evento o en el bloque acumulado): 113860 → SOD − 150 mm, 113861 → SID − 300 mm, 113941 → SID, 113965 → 1000 mm. Se reconoce también el texto equivalente y el que escribe Philips («15cm below BeamIsocenter»; en el RDSR del caso de demostración da 660 mm en los 99 eventos, igual que 113737). Sin definición utilizable se recurre, como antes, a eventos vecinos con la misma geometría y, ahora también con la política de investigación activa, al punto de referencia del perfil, en lugar de detener el cálculo.
- Si faltan los dos lados y el área de la colimación (113788, 113789, 113790), el área en el punto de referencia se estima como KAP/Ka,r (haz uniforme) y se lleva al plano del campo con el inverso del cuadrado: cuadrado o círculo según el perfil. En el RDSR del caso de demostración, esta estimación da una mediana del 93,5 % del área registrada (5–95 %: 76–95 %).
- Cada sustitución queda en la calidad del evento, en `original` y en `assumptions`. El control KAP/área de los eventos con campo estimado se marca como no independiente. Un valor presente pero inválido (cero o negativo), un solo lado de colimación o la falta de KAP o Ka,r siguen deteniendo el cálculo.

### Calibración de la mesa con el perfil nuevo

- `python -m skindose_verifier.table_calibration --perfil` acepta el perfil del equipo en formato simplificado (sustituye `table.readings_to_motion`, con las tomas en su `source`), una configuración interna con la mesa escrita dentro o un perfil de mesa antiguo. La salida conserva el formato de la entrada y la pantalla muestra la evidencia de cada columna.
- Se retira `config/mesa_azurion_hemodinamica_1.json`: su contenido está en `config/perfil_azurion_hemodinamica_1.json` y en las configuraciones internas. Se conserva como dato de prueba del formato antiguo (`tests/data/mesa_formato_antiguo.json`). El lanzador ya no busca ese archivo por su nombre en la carpeta del caso; una mesa separada se indica con `--mesa`.

### Motor sin referencias a una marca

- El bloque interno `azurion_profile` pasa a llamarse `research_policy`, sin `name`. El nombre anterior se sigue leyendo (no ambos a la vez). La recuperación de distancias desde eventos vecinos vive en `skindose_verifier/research_policy.py`; `skindose_verifier.azurion` conserva la especificación publicada del Azurion y su inspección de compatibilidad, y sigue exportando `prepare_events`.
- Mensajes de error y del lanzador sin la marca: «Evento i/n … distancias inválidas», «Política de investigación desactivada…», «perfil anterior a DermaDose 0.7.0». Los perfiles internos distribuidos usan `research_policy`; `audit.research_policy` sustituye a `audit.azurion_profile` en los resultados.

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
