# Fase 2, avance de la entrega 7: perfiles de casos y lote

## Corrección de la carga de perfiles

La lista anterior solo incluía `equipos/` y `_perfiles/`. Ahora incorpora los
perfiles JSON situados directamente en las carpetas de los casos, sin exigir que
el caso tenga ya un RDSR o resultados. Indica «Caso: nombre de carpeta» y permite
consultarlos, descargarlos y duplicarlos en la biblioteca. Son de solo lectura:
los cambios en la biblioteca no modifican las copias de los casos.

Los archivos auxiliares que no tienen estructura de perfil, como datos del
informe o metadatos de una superficie, se excluyen. Se rechazan enlaces externos
y rutas ajenas al caso. El editor sigue dirigido al formato de siete bloques;
no convierte automáticamente perfiles internos antiguos.

## Comparar perfiles

El botón Comparar permite elegir un segundo perfil distribuido, de biblioteca o
de un caso. La tabla muestra únicamente los campos con diferente valor u origen.
Distingue los campos ausentes y conserva las unidades en sus nombres originales.
Las notas internas no intervienen en la comparación. Los números se presentan
con coma decimal. Consultar y comparar no modifica los archivos.

## Calcular seleccionados

En Casos se pueden seleccionar hasta 50 casos completos y pulsar Calcular
seleccionados. Antes de encolar se comprueba todo el lote: si falta una entrada,
hay opciones inválidas o existe un trabajo activo para uno de los casos, no se
encola ninguno. Cada cálculo usa sus opciones guardadas, incluidas las opciones
de informe y posición; los valores no indicados mantienen los del motor.

El panel muestra cuántos han finalizado, cuántos han fallado y cuántos se han
cancelado. Cada caso ofrece Ver progreso y, mientras esté activo, Cancelar.
Un fallo no impide calcular los siguientes. Se conserva la publicación transaccional
de resultados de la cola existente. El panel del lote corresponde a la sesión
actual del navegador; los trabajos y registros siguen en el servidor al recargar.

## Comprobación manual en Windows

1. Actualizar y reiniciar la aplicación sin cálculos activos. Abrir Perfiles.
2. Comprobar que las copias de las carpetas de casos aparecen como «Caso: …».
   Consultar una: los campos y Guardar deben estar desactivados.
3. Duplicarla en la biblioteca. Compararla con el original: no debe haber diferencias.
4. Cambiar un valor o un origen de la copia y comparar de nuevo: debe aparecer
   únicamente el campo correspondiente. Comprobar que el original no cambia.
5. Seleccionar dos casos completos en Casos, con diferentes opciones de informe.
   Calcular seleccionados y comprobar el contador y los registros individuales.
6. Cancelar un trabajo en cola y comprobar que el siguiente continúa. Para un
   fallo de cálculo, comprobar que el mensaje se identifica junto al caso afectado.

Pruebas: `python -m pytest tests/app`. Las de interfaz requieren el extra
`.[interfaz]` y Chromium, o `DERMADOSE_TEST_CHROME` apuntando a Chrome instalado.
Los ensayos del lote usan procesos simulados; no constituyen una validación clínica.

Este avance cubre la carga de perfiles, la comparación y el cálculo en lote.
Quedan pendientes de la entrega 7 la caracterización del haz y la copia de perfiles
de biblioteca a casos, con sus tablas espectrales independientes.

![Comparación con un caso sintético](capturas/entrega7/comparacion_perfiles.png)

![Resumen de un lote sintético](capturas/entrega7/calculo_lote.png)
