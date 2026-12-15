# Cálculo por salas

**Casos** permite ajustar un cálculo individual. **Salas** agrupa los procedimientos de un angiógrafo y aplica las opciones comunes de su sala. Ambos espacios usan el motor y la base de resultados existentes.

## Crear y usar una sala

1. Abrir **Salas → Nueva sala**. Indicar nombre, perfil y fecha desde la que aplica. Si se van a importar informes antiguos, la primera vigencia debe cubrir su fecha. Registrar el número de serie o el nombre de estación DICOM sirve para verificar la procedencia.
2. Abrir la sala y pulsar **Importar RDSR**. Introducir o explorar la ruta de la exportación local del PACS. Revisar la vista previa y confirmar. Los archivos que no son RDSR se omiten, los repetidos se detectan y las incidencias se muestran en la ficha. La confirmación de procedencia permite aceptar informes sin un identificador de equipo comprobable. Una discrepancia explícita sigue pendiente de revisión.
3. Dejar DermaDose en marcha. Los procedimientos de sala se ejecutan uno a uno. La ficha permite filtrar el historial, abrir los resultados, pausar los próximos trabajos, cancelar y volver a intentar un fallo. Para corregir una incidencia de importación, revisar el perfil o la exportación y volver a importar.
4. Si cambia el equipo, el perfil o las opciones comunes, crear una **Nueva configuración** con su fecha de vigencia. Se selecciona por fecha del procedimiento y se fija al importar. Un cambio posterior conserva la versión de los trabajos anteriores. Las salas vacías se pueden eliminar y las que tienen historial se archivan y se pueden reactivar.

## Funcionamiento y comprobación

Las salas son propias de la carpeta de trabajo seleccionada. DermaDose copia los RDSR aceptados al importar y materializa sus carpetas de cálculo al iniciar cada trabajo. Cada procedimiento se guarda en `salas/<nombre de la sala>/<identificador>` dentro de la carpeta de trabajo; el identificador es el nombre de su carpeta en la exportación del PACS y debe ser único en toda la carpeta de trabajo. Los procedimientos importados antes de esta organización conservan su carpeta `sala-<id>` en la raíz. El original del PACS permanece en su sitio. Los procedimientos de sala no aparecen en la lista de Casos. Al terminar sí aparecen en Resultados, donde se pueden abrir sus informes y mapas.

El registro de salas, versiones, incidencias y cola reside en la carpeta interna `_salas` de la carpeta de trabajo. Tras reiniciar, los pendientes de la carpeta activa se recuperan y los cálculos interrumpidos se pueden reintentar. Los resultados válidos se publican mediante el mecanismo de trabajos existente. Conviene respaldar la carpeta de trabajo completa para conservar las referencias.

Para comprobar el flujo en Windows, crear dos salas con equipos distintos y revisar una exportación sintética que incluya un RDSR válido, un duplicado, un equipo que no coincida y un archivo ilegible. Verificar los recuentos, pulsar **Importar y calcular** y comprobar que el caso válido termina y los otros quedan clasificados. Pausar otra importación, reiniciar y comprobar que la cola persiste.

Las pruebas iniciales usan datos sintéticos. Antes de usar el flujo con volumen hospitalario, comprobar qué identificadores exporta cada sala, comparar una muestra con el cálculo manual y medir tiempos y espacio.
