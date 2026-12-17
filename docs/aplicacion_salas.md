# Cálculo por salas

**Casos** permite ajustar un cálculo individual. **Salas** agrupa los procedimientos de un angiógrafo y aplica las opciones comunes de su sala. Ambos espacios usan el motor y la base de resultados existentes.

## Crear y usar una sala

1. Abrir **Salas → Nueva sala**. Indicar nombre, perfil y fecha desde la que aplica. Si se van a importar informes antiguos, la primera vigencia debe cubrir su fecha. Registrar el número de serie o el nombre de estación DICOM sirve para verificar la procedencia.
2. Abrir la sala y pulsar **Importar RDSR**. Introducir o explorar la ruta de la exportación local del PACS. Revisar la vista previa y confirmar. Los archivos que no son RDSR se omiten, los repetidos se detectan y las incidencias se muestran en la ficha. La confirmación de procedencia permite aceptar informes sin un identificador de equipo comprobable. Una discrepancia explícita sigue pendiente de revisión.
3. Dejar DermaDose en marcha. Los procedimientos de sala se ejecutan uno a uno. La ficha permite filtrar el historial, abrir los resultados, pausar los próximos trabajos, cancelar y volver a intentar un fallo. Para corregir una incidencia de importación, revisar el perfil o la exportación y volver a importar.
4. Si cambia el equipo, el perfil o las opciones comunes, crear una **Nueva configuración** con su fecha de vigencia. Se selecciona por fecha del procedimiento y se fija al importar; un procedimiento anterior a todas las fechas de vigencia usa la configuración más antigua, sin pedir que esté dentro de ellas. Un cambio posterior conserva la versión de los trabajos anteriores. Las salas vacías se pueden eliminar y las que tienen historial se archivan y se pueden reactivar.

## Funcionamiento y comprobación

Las salas son comunes a todas las carpetas de casos. DermaDose copia los RDSR aceptados al importar y materializa sus carpetas de cálculo al iniciar cada trabajo. Las salas no dependen de la carpeta de casos abierta: viven en una carpeta fija, `salas`, junto al programa (`DermaDose/salas`). La carpeta `_salas` es el registro interno (oculta en Windows; no hay que tocarla). Al abrir la aplicación, las salas y los procedimientos importados con versiones anteriores se llevan a sus carpetas. Al crear una sala se crea su carpeta, con el nombre que se le dio; al importar, cada RDSR queda ya en ella, en una carpeta por procedimiento, con su identificador (el nombre de su carpeta en la exportación del PACS, único entre todas las salas). Ahí están también el registro (`_salas`) y la base de resultados de las salas (`dermadose.sqlite`). Resultados y la dosis acumulada juntan esa base con la de la carpeta de casos abierta. El original del PACS permanece en su sitio. Los procedimientos de sala no aparecen en la lista de Casos. Al terminar sí aparecen en Resultados, donde se pueden abrir sus informes y mapas.

El registro de salas, versiones, incidencias y cola reside en `DermaDose/salas/_salas`. Tras reiniciar, los pendientes de la carpeta activa se recuperan y los cálculos interrumpidos al cerrarse el programa (o por un apagado o reinicio) vuelven solos a la cola, con el mensaje «Relanzado al abrir DermaDose». Un procedimiento que ya se interrumpió 3 veces se queda en «interrumpido» para reintentarlo a mano; los cancelados y los fallidos tampoco se relanzan. Mientras hay cálculos en la cola, DermaDose pide a Windows que no suspenda el equipo por inactividad (la pantalla se puede apagar y la sesión bloquear); cerrar la tapa o suspender a mano sigue suspendiendo, y el cálculo continúa al despertar. Los resultados válidos se publican mediante el mecanismo de trabajos existente. Conviene respaldar la carpeta `DermaDose/salas` completa (Git no la incluye ni la borra al actualizar).

Para comprobar el flujo en Windows, crear dos salas con equipos distintos y revisar una exportación sintética que incluya un RDSR válido, un duplicado, un equipo que no coincida y un archivo ilegible. Verificar los recuentos, pulsar **Importar y calcular** y comprobar que el caso válido termina y los otros quedan clasificados. Pausar otra importación, reiniciar y comprobar que la cola persiste.

Las pruebas iniciales usan datos sintéticos. Antes de usar el flujo con volumen hospitalario, comprobar qué identificadores exporta cada sala, comparar una muestra con el cálculo manual y medir tiempos y espacio.


## Archivar o eliminar una sala

- **Archivar** la oculta de la cola y conserva todo; se puede reactivar.
- **Eliminar** (también desde una sala archivada) borra la sala por completo: sus procedimientos, los RDSR importados, sus resultados, sus configuraciones y su carpeta `salas/<sala>`. Pide escribir el nombre de la sala y no se puede deshacer. Los archivos de la exportación original no se tocan, y si la carpeta de la sala contiene archivos ajenos a DermaDose, se conserva.


## Procedimientos repetidos

Los repetidos se buscan solo dentro de la misma sala: si importas en una sala un procedimiento que ya está en ella, la vista previa lo marca como repetido y no se vuelve a importar. El mismo procedimiento sí se puede importar en otra sala sin errores. Como los resultados se guardan por nombre de carpeta, si el identificador ya existe en otra sala la carpeta nueva se llama `<identificador> (<sala>)`. La dosis acumulada lo sigue contando una sola vez.


## Importar varias carpetas a la vez

En el diálogo de importación, **Seleccionar carpetas en Windows** abre el selector de Windows, donde se pueden marcar varias carpetas arrastrando el ratón o con Ctrl o Mayús; al pulsar **Importar** se importan todas juntas. También se pueden escribir varias rutas en el campo, separadas por `;`. Con varias carpetas, el identificador de un RDSR suelto dentro de una de ellas es el nombre de esa carpeta; si está en una subcarpeta, el de la subcarpeta. Las carpetas elegidas que están dentro de otra elegida no se leen dos veces.


## Editar el perfil de una sala

Cada configuración de sala guarda una copia de su perfil. Al guardar ese perfil en **Perfiles**, la copia de todas las salas que lo usan se actualiza en el momento y, al volver a **Salas**, la sala muestra el aviso «Se ha cambiado el perfil de esta sala», con la fecha y la hora del cambio (en la lista de salas: «Activa · perfil cambiado»). El aviso se cierra con **OK**. Si hay procedimientos calculados con la versión anterior, lo indica y ofrece **Recalcularlos**. Una configuración con un procedimiento calculándose se actualiza al abrir de nuevo la aplicación.

## Procedimientos a la vez

La cola de salas calcula tantos procedimientos a la vez como indique «Procedimientos a la vez» en la página de salas (preferencia `paralelo` de la aplicación, de 1 a 8; por defecto 1, uno detrás de otro). El cambio se aplica sin reiniciar: los procedimientos que ya se están calculando terminan y los siguientes se reparten. Cada cálculo ocupa unos 0,7 GB de memoria (maniquí ICRP) y un núcleo del procesador la mayor parte del tiempo, así que conviene no pasar del número de núcleos menos uno ni de lo que permita la memoria libre. No acelera un procedimiento suelto, solo los lotes. `python -m dermadose.app --paralelo N` fija el valor al arrancar.
