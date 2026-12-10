# Fase 2, entrega 5: visor integrado, acumulado y comparación

La entrega continúa después del explorador de resultados. La ficha de Resultados
reúne ahora el visor de fase 1, las posiciones de prueba, el acumulado por paciente
y la comparación de dos a cuatro casos. El motor y los formatos de entrada no cambian.

## Mover paciente

1. Abrir Resultados y pulsar un caso.
2. Ir a Mapa 3D. El visor se muestra dentro de la ficha; «Generar visor» permite
   recalcular con `--visor` si todavía falta.
3. Pulsar Mover paciente. Se reutilizan el panel de fase 1 y sus controles de
   desplazamiento lateral, longitudinal y giro.
4. Recalcular crea un trabajo independiente. Las variantes se guardan bajo
   `CASO/resultados/posiciones/`, sin registrarse en SQLite ni sustituir el cálculo original.
5. Reabrir la ficha y consultar Posiciones para comparar PSD y desplazamientos.
   Los porcentajes se calculan respecto a la posición original; si su PSD es cero,
   el porcentaje queda sin dato.

Los informes de las posiciones también se generan por la cola, cuando se solicitan
desde el visor. Los trabajos se pueden cancelar desde el panel de cálculo. Si se
modifican las entradas o el perfil del cálculo original, se pide recalcular el caso
antes de probar otra posición.

## Dosis acumulada

Cuando la base contiene más de un procedimiento con la misma clave seudónima, la
ficha avisa y añade Dosis acumulada. Se puede utilizar todo el histórico o una
ventana de días, terminada en el último procedimiento registrado del paciente.
La operación llama a `python -m dermadose.acumulado` en un proceso aparte.

El resumen presenta los procedimientos incluidos, las áreas por encima de 2, 3 y
5 Gy y el mapa disponible. Si los mapas son sumables sobre la misma superficie,
se muestra su PSD acumulada. Si las superficies difieren, se muestran los grupos
por superficie y la suma de las PSD, expresamente como cota superior.

La interfaz no envía la clave seudónima ni permite introducir identificadores del
paciente para buscar. Los cálculos conservan su resultado bajo
`CASO/resultados/acumulado/`; una cancelación o un fallo conserva el acumulado anterior.

## Comparar casos

Marcar entre dos y cuatro filas de Resultados y pulsar Comparar. La ficha presenta
las magnitudes en columnas y la diferencia relativa respecto al primer caso
seleccionado. Un dato ausente o una referencia igual a cero no produce un porcentaje.
La selección se conserva al paginar y se limpia al cambiar filtros o carpeta.

## Decisiones de integración

- La aplicación adapta `visor_servidor.Session` en `servicios/interactivo.py`.
  Las URL del panel se montan bajo `/caso/ID/interactivo/`; la orden de fase 1
  sigue disponible sin cambios.
- El POST de recálculo conserva la respuesta síncrona del visor original, pero
  espera a un trabajo en la cola. El cálculo se ejecuta en otro proceso; otros
  hilos HTTP siguen atendiendo la interfaz y la cancelación.
- Los trabajos auxiliares se publican desde una carpeta temporal después de
  terminar correctamente. Nunca se registran posiciones en la base.
- El informe y los visores se incrustan con permiso de marco solo para el propio
  servidor. El visor interactivo añade acceso al mismo origen para llamar a su API;
  las escrituras exigen `X-DermaDose: 1` y mantienen las comprobaciones de Host y Origin.
- Se incorpora `POST /api/resultados/comparar` con `{ids:[...]}` para la comparación.
  El acumulado añade GET/POST `/api/resultados/ID/acumulado` y el mapa
  `/caso/ID/acumulado.png`.
- El editor de perfiles corresponde a la entrega 6. El número de versión se mantiene
  hasta la entrega final de pulido y documentación.

## Comprobación en Windows

Con una carpeta de casos sintéticos calculados, iniciar `python -m dermadose.app`.
Recorrer Comparar, Dosis acumulada y Mover paciente; cancelar una posición y comprobar
que el cálculo original sigue disponible. Abrir un caso sin visor y generar uno.
Comprobar el PDF incrustado y las posiciones guardadas al cerrar y reabrir la ficha.

Las pruebas usan casos sintéticos. `tests/test_app_recalculo_real.py` verifica que
el mapa de un desplazamiento cero por la aplicación coincide con el de la CLI y
que no cambian las huellas de entrada. Las pruebas de interfaz sustituyen WebGL,
mantienen el panel real de fase 1 y comprueban que no hay peticiones externas.

```powershell
python -m pytest
node --test tests/app/resultados_compat.test.cjs
python -m pip install -e ".[interfaz]"
python -m playwright install chromium
python -m pytest tests/app/test_interfaz_resultados.py
```

Se puede usar Chrome instalado indicando `DERMADOSE_TEST_CHROME` y guardar capturas
de la prueba en la carpeta indicada por `DERMADOSE_CAPTURAS`.

## Capturas con datos sintéticos

![Posiciones de prueba](capturas/entrega5/posiciones.png)

![Dosis acumulada](capturas/entrega5/acumulado.png)
