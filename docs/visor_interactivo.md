# Visor 3D interactivo: mover al paciente sobre el tablero y recalcular

Cuando la colocación del paciente es supuesta (maniquí ICRP, distancias de cabecera u hombros por defecto), el visor interactivo permite probar otras posiciones sobre el tablero y ver cómo cambian el mapa y la PSD. Cada posición se calcula con el mismo motor y el mismo perfil que el caso original; no es una aproximación.

## Abrirlo

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --visor-interactivo
```

o con doble clic en `EJECUTAR_VISOR_INTERACTIVO.bat` (pregunta la carpeta del caso, el perfil y la superficie, como `EJECUTAR_EJEMPLO.bat`).

DermaDose calcula el caso como siempre (resultados, informe y registro en la base SQLite) y abre el visor en el navegador desde un servidor local: solo es accesible desde ese ordenador (`127.0.0.1`) y no necesita instalar nada más. La ventana de la consola debe quedar abierta mientras se usa el visor; se cierra con Ctrl+C. `--puerto` fija el puerto si hace falta.

## Usarlo

El panel «Posición sobre el tablero» (botón arriba a la derecha para ocultarlo) tiene tres controles:

| Control | Sentido positivo | Límite |
|---|---|---|
| Lateral (mm) | Hacia la izquierda del tablero (+x del tablero) | ±300 mm en el panel (±1000 mm en la línea de órdenes) |
| Longitudinal (mm) | Hacia la cabecera (+z del tablero) | ±300 mm en el panel |
| Giro (°) | Alrededor del eje vertical; la cabeza gira hacia la izquierda del tablero | ±30° en el panel (±45° en la línea de órdenes) |

El desplazamiento se mide desde la posición del caso original. La altura no cambia: el paciente sigue apoyado en la colchoneta. El giro se hace alrededor del punto de anclaje del registro. El tablero se dibuja en gris y la colchoneta bajo carga en azul, en su posición respecto al paciente.

Al pulsar **Recalcular**, el programa repite el cálculo completo con el paciente desplazado (unos 45 s con el maniquí AM) y abre el visor de la nueva posición, con la misma vista de cámara. La tabla del panel lista todas las posiciones probadas con su PSD; un clic en una la vuelve a abrir.

## Qué se guarda

Cada posición es una variante del caso en `resultados/posiciones/pos_NN_latX_lonY_giroZ/`, con su visor, su informe y su auditoría completa: el desplazamiento queda en `auditoria/seleccion_entrada.json` (`placement.manual_offset`) y en `configuracion_efectiva.json` (`patient.ct_registration.manual_offset`), y el estado de la colocación pasa a `manual_offset_…`. `resultados/posiciones/historial.json` resume las posiciones. Las variantes no se registran en la base SQLite: la base conserva solo el cálculo original del caso.

## Desde la línea de órdenes

Las mismas posiciones se pueden calcular sin visor:

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --desplazamiento-longitudinal-mm 50 --desplazamiento-lateral-mm -20 --giro-deg 5 --salida "C:\casos\paciente01\resultados\prueba" --sin-base
```

## Cuándo tiene sentido

Con un maniquí la posición longitudinal real del paciente varía varios centímetros de un procedimiento a otro, así que probar posiciones da una idea de cuánto depende la PSD de esa hipótesis (en el caso de demostración, 5 cm cambian la PSD un 1–2 %). Con una TC registrada en el tablero la posición es una medida: desplazarla es un análisis «¿y si…?» y los resultados llevan la marca `manual_offset_` en la colocación.
