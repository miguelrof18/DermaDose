# Fase 2, entrega 6: editor de perfiles

La pantalla Perfiles permite consultar los perfiles distribuidos y mantener una
biblioteca propia en `CARPETA_DE_CASOS/_perfiles/`. La edición de esa biblioteca
no modifica los perfiles distribuidos ni las copias guardadas en los casos.

## Lista y biblioteca

La lista muestra sala y archivo, fabricante, modelo, ubicación, fecha de modificación,
estado de validación y número de datos supuestos. Los perfiles distribuidos se pueden
consultar, descargar y duplicar. Para crear uno propio se puede partir de la plantilla,
duplicar un perfil o importar un JSON. La plantilla contiene campos pendientes: no se
puede guardar como perfil válido hasta completarlos.

Los perfiles propios se pueden editar, renombrar y mover a la papelera. Renombrar cambia
el nombre del archivo; el nombre de la sala se edita en Equipo. La papelera está en
`_perfiles/_papelera/` y no se borra definitivamente ningún perfil desde la interfaz.
Un archivo importado con `extends` se rechaza; la importación ofrece retirarlo
explícitamente conservando los otros campos, que después deben pasar la validación.

## Editar

El formulario se genera desde `servicios/esquema_perfil.py`, en ocho bloques:
Equipo, Geometría, Haz, Calibración, Mesa, Paciente, Dosimetría y Factores por defecto. El índice lateral
lleva a cada bloque y señala errores y datos supuestos. Cada campo incluye su unidad
y la ayuda de la plantilla.

- Los números aceptan coma o punto; en pantalla se presentan con coma.
- Los datos que admiten origen en el formato del motor tienen un campo Origen.
  Al rellenarlo se guarda el par `value`/`source`; al vaciarlo se considera supuesto.
- Los campos opcionales tienen «No indicar». Al desactivar un dato se quita la clave,
  sin sustituirla por un valor nulo.
- Las notas de los bloques, las ayudas y los campos ajenos a los controles se conservan.
- Hay controles específicos para CHR, CF por tensión, dimensiones, matriz, signos de
  ángulos, referencia medida, transmisión T₀ y núcleo de retrodispersión.
- «Factores por defecto» admite a mano la calibración, la transmisión de la mesa, la
  retrodispersión y la conversión aire–agua de una sala sin caracterizar. «Rellenar con
  valores orientativos» completa solo los que estén en blanco. Bajo cada factor se indica
  si se usa en todos los eventos o solo como reserva
  ([detalle](perfil_equipo.md#factores-por-defecto)).
- Las tablas espectrales son de solo lectura. Su generación corresponde a la entrega 7.

La validación se solicita tras 400 ms sin cambios. Los errores aparecen junto al campo;
Guardar se desactiva mientras haya datos incorrectos o una validación pendiente. La tabla
de CHR indica medida, modelo y diferencia, con aviso textual y color si supera el 5 %.
Al salir con cambios pendientes se pide confirmación.

## Guardado y validación

El servidor usa `to_internal` con una copia del perfil y fuerza los factores de
Benmakhlouf exclusivamente para esta comprobación. No ejecuta SpekPy ni construye
tablas espectrales. La interfaz avisa de que la comprobación espectral se realizará
al calcular o caracterizar; la comparación de CHR de esta vista es provisional.
El perfil original y su selección de factores no se alteran al validar.

Se admiten dos validaciones simultáneas, con un máximo de 20 segundos de espera por
petición. La interfaz descarta las respuestas antiguas cuando hay ediciones nuevas.

Guardar sin cambios mantiene los bytes originales. Un guardado con cambios conserva
el orden de las claves y usa UTF-8 sin BOM, sangría de dos espacios y salto final.
Antes de sustituir el archivo se guarda su versión anterior en `_perfiles/_historial/`.
Se conservan 20 versiones por perfil; las más antiguas se trasladan a la papelera.

La versión abierta combina fecha de modificación y SHA-256. Se comprueba antes y
después de validar, de modo que un cambio externo produce un conflicto y exige recargar;
el archivo externo no se sobrescribe. La escritura final utiliza un temporal y reemplazo
atómico en la misma carpeta.

## Decisiones respecto al esquema inicial

La autoridad de formato es el lector actual de DermaDose. Los desplegables y listas
que el lector no admite envueltos en `value`/`source` conservan su formato directo;
el editor no introduce estructuras que el motor no pueda leer. Tampoco ofrece campos
retirados, como `dosimetry.aluminium_fallback`. Las claves existentes que no se editan
se conservan; el motor identifica las que no admite.

La plantilla y los perfiles se copian completos, sin herencia. No se convierte
automáticamente un perfil interno antiguo al formato de siete bloques. La copia de
perfiles de la biblioteca a los casos, su comparación avanzada, la caracterización del
haz y el lote se implementarán en la entrega 7, conforme al plan.

## Comprobación en Windows

1. Abrir Perfiles y consultar un perfil distribuido: los campos y Guardar deben estar
   desactivados.
2. Duplicarlo en la biblioteca y guardar sin editar: el archivo debe quedar idéntico.
3. Vaciar la densidad del carbono: debe aparecer un error junto al campo. Escribir un
   número con coma y guardar; comprobar que se mantiene su origen.
4. Cambiar CF a Por tensión, completar dos tensiones y factores, y guardar.
5. Editar el archivo por otro medio mientras está abierto: Guardar debe indicar el
   conflicto y conservar la versión externa.
6. Importar, renombrar y mover un perfil a la papelera. Comprobar el historial y los
   avisos de cambios sin guardar.

Pruebas de servicios y API: `python -m pytest tests/app/test_perfiles.py`.
Pruebas de interfaz: instalar el extra `.[interfaz]` y Chromium para Playwright y ejecutar
`python -m pytest tests/app/test_interfaz_perfiles.py`. También se puede señalar Chrome
instalado con `DERMADOSE_TEST_CHROME`.

## Capturas con perfiles de prueba

![Biblioteca de perfiles](capturas/entrega6/biblioteca_perfiles.png)

![Editor, calibración por tensión](capturas/entrega6/editor_perfiles.png)
