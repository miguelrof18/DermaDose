# Perfiles avanzados y revisión de la aplicación

Se completa la entrega 7 con la caracterización del haz y la copia de perfiles de
biblioteca a casos. La caracterización requiere SpekPy, un perfil válido guardado,
ángulo del ánodo y tres CHR. El botón indica los requisitos que faltan. El trabajo
se puede cancelar desde el panel y, al terminar, ofrece abrir el nuevo perfil.
La salida tiene nombre nuevo: nunca sustituye el perfil original. Las tablas y el
JSON se publican desde una carpeta temporal; un fallo conserva el original.

En Nuevo caso y Sustituir perfil aparecen también los perfiles de `_perfiles`.
La sustitución pide confirmación y recuerda recalcular. Las tablas se copian al
caso con un nombre independiente y el JSON copiado se ajusta a esa ruta relativa.
Los cambios posteriores en biblioteca no afectan al caso. Las tablas anteriores
no se eliminan automáticamente al sustituir un perfil, para conservar trazabilidad.

## Revisión y correcciones

- Corregida la limpieza de una creación fallida de caso cuando contiene carpetas.
- Rechazadas bibliotecas enlazadas fuera de la raíz y tablas fuera del perfil.
- Se conserva la publicación transaccional de resultados y la cancelación de procesos.
- Los errores de la herramienta de caracterización se muestran también en el panel.
- Revisión de regresiones de perfiles, lotes, informes, visor, posiciones y resultados
  mediante las pruebas de aplicación y una selección de pruebas del motor.
- Sin cambios en los modelos físicos, referencias dosimétricas ni pestañas retiradas.

## Presentación

Tema oscuro con mayor jerarquía tipográfica, navegación activa más clara, tablas
con filas alternas, cabeceras contrastadas, controles espaciados y paneles de progreso
más legibles. Se mejora la adaptación a pantallas pequeñas sin recursos externos.

## Comprobación manual

1. Abrir Perfiles. Sin SpekPy, comprobar el aviso y el botón desactivado.
2. Con SpekPy instalado, abrir un perfil válido con ánodo y tres CHR, guardar,
   recargar y caracterizar con un nombre nuevo. Abrir el resultado desde el panel.
3. Cancelar otro trabajo y comprobar que el perfil original permanece intacto.
4. Elegir un perfil de biblioteca al crear o editar un caso. Confirmar la sustitución,
   comprobar la ruta relativa de las tablas copiadas y recalcular.
5. Modificar las tablas originales y comprobar que las del caso no cambian.
6. Revisar Casos, Perfiles y Resultados en ventanas amplias y estrechas.

Las pruebas de publicación de la caracterización emplean un proceso simulado.
No se ha realizado una validación clínica ni se ha certificado físicamente el haz.
La caracterización real requiere las medidas del equipo y el entorno SpekPy.

Mejoras posteriores propuestas: recuperar el panel completo del lote tras recargar,
mostrar el consumo de disco de las tablas y ofrecer una limpieza explícita de recursos
sin uso. Estas mejoras no se activan automáticamente ni eliminan datos del usuario.
