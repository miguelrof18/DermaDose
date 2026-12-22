# La aplicación

Se abre con `EJECUTAR_DERMADOSE.bat` (o `python -m dermadose.app`) y funciona en el navegador, solo
desde ese ordenador. La primera vez pide una **carpeta de casos**: ahí se guardan la biblioteca de
perfiles y los resultados de los casos calculados desde la línea de órdenes. Se cambia con «Cambiar
carpeta».

Tiene tres secciones:

- **Salas**: importar los RDSR de un angiógrafo y calcularlos en cola. Tiene su
  [guía propia](aplicacion_salas.md).
- **Perfiles**: describir los equipos.
- **Resultados**: consultar, exportar y revisar lo calculado.

## Perfiles

La lista reúne los perfiles distribuidos con el programa y los de la biblioteca propia
(`CARPETA_DE_CASOS/_perfiles/`). Se puede partir de la plantilla, duplicar un perfil o importar un
JSON. La plantilla no se puede guardar hasta completar lo que le falta. Eliminar un perfil propio lo
mueve a `_perfiles/_papelera/`; uno distribuido solo se oculta de la lista.

El menú de la izquierda lleva a cada bloque: Equipo, Geometría, Haz, Mesa, Dosimetría y Factores por
defecto. Qué es cada campo está en [Perfil de equipo](perfil_equipo.md) y en la «Ayuda» de cada uno.

- Los números aceptan coma o punto.
- «No indicar» quita un dato opcional del perfil.
- **Factores por defecto** permite calcular con una sala sin caracterizar: se escriben a mano la
  calibración, la transmisión de la mesa, la retrodispersión y la conversión aire–agua
  ([detalle](perfil_equipo.md#factores-por-defecto)).
- **Caracterizar el haz** ajusta la filtración a las CHR medidas y crea un perfil nuevo con sus
  tablas. Necesita SpekPy, el ángulo del ánodo, tres CHR y el perfil guardado.

El perfil se comprueba mientras se edita y no se puede guardar con errores. Esa comprobación usa las
tablas de Benmakhlouf; la espectral se hace al calcular o al caracterizar. Cada guardado conserva la
versión anterior en `_perfiles/_historial/` (20 por perfil). Si el archivo ha cambiado en el disco
mientras se editaba, no se sobrescribe: hay que recargarlo.

Guardar un perfil actualiza las salas que lo usan y ofrece recalcular sus procedimientos.

![Editor de perfiles](capturas/editor_perfiles.png)

## Resultados

La tabla junta los procedimientos de las salas y los casos de la carpeta abierta. Se filtra por
paciente, fecha, procedimiento, sala, PSD o seguimiento, y se exporta a CSV. El identificador del
paciente se busca completo; no se muestra ni se guarda. «Reconstruir la base» rehace la base de datos
a partir de las carpetas de resultados.

La ficha de cada procedimiento tiene estas pestañas:

- **Resumen**: PSD, PSD en 1 cm², Ka,r, PKA, área con 3 Gy o más, tiempo de escopia y eventos.
- **Informe**: abre el PDF o lo genera con los resultados guardados, sin recalcular la dosis.
- **Mapa 3D**: el visor. No se genera por defecto; «Generar visor 3D» recalcula el procedimiento con
  él. **Mover paciente** prueba otras posiciones ([visor interactivo](visor_interactivo.md)).
- **Posiciones**: las posiciones probadas y su diferencia de PSD con la original. Se guardan en
  `resultados/posiciones/`, sin entrar en la base.
- **Dosis acumulada**: aparece si el paciente tiene varios procedimientos. Suma los mapas calculados
  sobre la misma superficie, con todo el histórico o los últimos días. Si las superficies difieren, da
  la suma de las PSD como cota superior ([detalle](resultados.md#dosis-acumulada-de-un-paciente)).

![Dosis acumulada, con datos sintéticos](capturas/acumulado.png)

![Posiciones de prueba, con datos sintéticos](capturas/posiciones.png)

## Pruebas de la interfaz

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test,interfaz]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests/app
```

`DERMADOSE_TEST_CHROME` indica un Chrome ya instalado y `DERMADOSE_CAPTURAS`, una carpeta donde
guardar las capturas de esta guía. Todo usa datos sintéticos.
