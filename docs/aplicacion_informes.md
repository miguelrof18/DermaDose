# Informes en la aplicación

En Casos → Abrir, las secciones son Ficha, Mesa y Factores dosimétricos.
Las flechas del teclado recorren las tres pestañas.

En Ficha → Opciones de cálculo, «Generar informe PDF» permite elegir si el
siguiente cálculo crea el informe. Está activado por defecto y se guarda por
caso. Es independiente del modo rápido, que omite las figuras PNG.
La línea de órdenes admite `--informe` y `--sin-informe`; sin ambas opciones
mantiene el comportamiento anterior (sin PDF en modo rápido).

Cuando existe `resultados/informe_dosimetrico.pdf`, el botón «Ver informe»
aparece en el listado Casos, dentro de Abrir y en la columna Informe de
Resultados. Abre el PDF en otra pestaña. En casos calculados sin PDF, Abrir
ofrece «Generar informe», que usa los resultados guardados sin recalcular la
dosis. Al finalizar aparece también un enlace junto al estado del trabajo.

Después de actualizar el repositorio, hay que reiniciar DermaDose y recargar
la página para que el servidor y la interfaz usen la misma versión.
