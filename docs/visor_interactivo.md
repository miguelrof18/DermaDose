# Visor 3D interactivo: mover al paciente sobre el tablero y recalcular

Cuando la colocación del paciente es supuesta (maniquí ICRP, distancias de cabecera u hombros por defecto), el visor interactivo permite probar otras posiciones sobre el tablero y ver cómo cambian el mapa y la PSD. Cada posición se calcula con el mismo motor y el mismo perfil que el caso original; no es una aproximación.

## Abrirlo

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --visor-interactivo
```

o con doble clic en `EJECUTAR_EJEMPLO.bat`, que pregunta la carpeta del caso y abre este visor. En la aplicación está en **Resultados → Mapa 3D → Mover paciente**.

DermaDose calcula el caso como siempre (resultados, informe y registro en la base SQLite) y abre el visor en el navegador desde un servidor local: solo es accesible desde ese ordenador (`127.0.0.1`) y no necesita instalar nada más. La ventana de la consola debe quedar abierta mientras se usa el visor; se cierra con Ctrl+C. `--puerto` fija el puerto si hace falta.

## Usarlo

El visor se abre como siempre. El botón **Mover paciente** (arriba a la derecha) entra en el modo de edición:

- En la vista 3D aparecen el tablero (gris) y la colchoneta bajo carga (azul). El maniquí y sus dosis no cambian: el desplazamiento se ve solo en la vista desde arriba y se aplica al recalcular.
- El desplegable muestra el tablero visto desde arriba (cabecera arriba, izquierda del tablero a la derecha de la pantalla) con la silueta del paciente y la PSD en rojo. Con **Desplazar**, se hace clic en el paciente y se arrastra; con **Girar**, el arrastre lo gira alrededor de la cruz (el punto de anclaje). Los valores se ven y se pueden escribir en las casillas y deslizadores:

| Control | Sentido positivo | Límite |
|---|---|---|
| Lateral (mm) | Hacia la izquierda del tablero (+x del tablero) | ±300 mm en el visor (±1000 mm en la línea de órdenes) |
| Longitudinal (mm) | Hacia la cabecera (+z del tablero) | ±300 mm en el visor |
| Giro (°) | Alrededor del eje vertical; la cabeza gira hacia la izquierda del tablero | ±30° en el visor (±45° en la línea de órdenes) |

El desplazamiento se cuenta desde la posición original del caso. La altura no cambia: el paciente sigue apoyado en la colchoneta. **Deshacer** vuelve a la posición que se está viendo.

Al pulsar **Recalcular**, el programa repite el cálculo completo con el paciente en la nueva posición (unos 30 s con el maniquí AM; las posiciones de prueba no generan figuras PNG ni el informe PDF, que se crea en unos segundos al pulsar «Descargar informe» en esa posición) y abre su visor, en modo de edición y con la misma vista de cámara. La tabla del desplegable lista todas las posiciones probadas con su PSD; un clic en una la vuelve a abrir. **Salir de la edición** oculta el tablero y devuelve el paciente a la posición calculada.

## Qué se guarda

Mover al paciente no cambia el perfil del equipo ni el caso: el desplazamiento solo vale para el cálculo de esa posición de prueba. El caso sigue colocado como dice el perfil (centrado en el tablero y con los hombros a la distancia del borde de cabecera que indica el perfil), y el visor se abre siempre en esa posición original. Si el caso se vuelve a calcular, las posiciones de prueba anteriores salen de la lista.

Cada posición es una variante del caso en `resultados/posiciones/pos_NN_latX_lonY_giroZ/`, con su visor, su mapa numérico, sus eventos y su auditoría completa (el informe PDF, si se pide desde el visor): el desplazamiento queda en `auditoria/seleccion_entrada.json` (`placement.manual_offset`) y en `configuracion_efectiva.json` (`patient.ct_registration.manual_offset`), y el estado de la colocación pasa a `manual_offset_…`. `resultados/posiciones/historial.json` resume las posiciones. Las variantes no se registran en la base SQLite: la base conserva solo el cálculo original del caso.

## Desde la línea de órdenes

Las mismas posiciones se pueden calcular sin visor:

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --desplazamiento-longitudinal-mm 50 --desplazamiento-lateral-mm -20 --giro-deg 5 --salida "C:\casos\paciente01\resultados\prueba" --sin-base
```

## Cuándo tiene sentido

Con un maniquí la posición longitudinal real del paciente varía varios centímetros de un procedimiento a otro, así que probar posiciones da una idea de cuánto depende la PSD de esa hipótesis (en el caso de demostración, 5 cm cambian la PSD un 1–2 %). Con una TC registrada en el tablero la posición es una medida: desplazarla es un análisis «¿y si…?» y los resultados llevan la marca `manual_offset_` en la colocación.

Desde la 1.3.0, tras «Recalcular» el visor no se recarga: cambian solo las dosis, el haz, las métricas y la tabla de posiciones, y se conservan la cámara y las opciones. Si la malla de la posición nueva no coincide, la página se recarga como antes.
