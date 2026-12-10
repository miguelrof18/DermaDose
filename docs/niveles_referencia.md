# Resumen de dosis por procedimiento

El panel Resultados presenta los casos por mes como barras contiguas. Los meses
sin casos entre el primero y el último aparecen con cero; se omiten fechas inválidas
o ausentes. La tabla de dosis sustituye la distribución de PSD y usa todos los casos
filtrados, independientemente de la página visible.
La gráfica mensual se dibuja como SVG local, sin cargar Plotly, y permite
desplazamiento horizontal si hay muchos meses. La tabla también permite
desplazamiento horizontal en pantallas estrechas.
Las dos tarjetas ocupan el ancho completo. La metodología está plegada bajo la
tabla. Si el servidor todavía no envía `procedimientos`, la interfaz calcula el
resumen a partir de todas las páginas filtradas, sin limitarlo a la página visible.
Las peticiones obsoletas se descartan al cambiar los filtros.

Por procedimiento se muestran casos, recuentos con PSD y Ka,r válidos, medias en Gy,
mediana de Ka,r, NRD y cocientes media/NRD y mediana/NRD en porcentaje.
Un 100 % equivale al NRD. Los valores ausentes, no finitos o negativos se excluyen
de la magnitud correspondiente, sin convertirse en cero.

## Referencias españolas

Sánchez et al., *Updating national diagnostic reference levels for interventional
cardiology and methodological aspects*, Physica Medica 70 (2020), 169–175:
[publicación primaria](https://pubmed.ncbi.nlm.nih.gov/32032801/).
El estudio multicéntrico español propone Ka,r de 530 mGy (0,530 Gy) para
coronariografía y 1300 mGy (1,300 Gy) para intervención coronaria percutánea.
Se identifican como propuestas nacionales publicadas, sin presentarlas como límites
legales ni como una actualización de 2026.

La [ACI-SEC, proyecto DOCCACI](https://www.aci-sec.es/index.php/registros-y-trabajos-cientifico/registro-de-intervencionismo-en-cardiopatias-congenitas)
recoge estas propuestas y describe la reanudación del proyecto en 2024.
Consulta de las fuentes: 10 de diciembre de 2026.

La media solicitada se compara descriptivamente. La mediana es el valor típico
para contrastar un grupo con el NRD; debe comprobarse la equivalencia de población
adulta, tamaño y complejidad. Véase la [Recomendación Euratom 2026/403](https://www.boe.es/buscar/doc.php?id=DOUE-L-2026-80276).
El NRD no establece un límite individual ni sustituye los niveles de seguimiento.

No se aplica un NRD de Ka,r a la PSD. Los procedimientos desconocidos, mixtos o
complejos conservan su nombre y muestran «No disponible», sin asignación por
coincidencias parciales. Las equivalencias explícitas admitidas están en
`PROCEDURE_ALIASES` en `dermadose/app/servicios/resultados.py`.
