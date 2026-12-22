# DermaDose

DermaDose estima la distribución de dosis de entrada sobre una superficie cutánea y su máximo (PSD) en procedimientos intervencionistas. Es un programa de investigación sin validación clínica.

## Instalar y abrir (Windows)

1. Descarga el repositorio: en GitHub, **Code → Download ZIP** y descomprímelo, o `git clone`. Conviene una carpeta fuera de OneDrive, por ejemplo `C:\DermaDose`.
2. Doble clic en **`INSTALAR_DERMADOSE.bat`**. Busca Python 3.10 o posterior; si no hay, ofrece instalar Python 3.12 para el usuario con `winget` (o indica cómo descargarlo de python.org). Crea el entorno `.venv` dentro de la carpeta, instala DermaDose con sus dependencias (la primera vez tarda unos minutos y necesita Internet) y ofrece un acceso directo «DermaDose» en el escritorio.
3. Doble clic en **`EJECUTAR_DERMADOSE.bat`** (o en el acceso directo) para abrir la aplicación en el navegador.

`EJECUTAR_DERMADOSE.bat` comprueba el entorno cada vez y lo prepara solo si falta, si se ha movido la carpeta o se copió el `.venv` de otro equipo, o si una actualización trae dependencias nuevas. No copies la carpeta `.venv` a otro ordenador: no es portable, y el lanzador la rehace. Para rehacerla a mano: `INSTALAR_DERMADOSE.bat --recrear`.

### Desde la línea de órdenes

Requiere Python 3.10 o posterior. En PowerShell, desde la raíz del repositorio:

```powershell
python herramientas\entorno.py instalar
.\.venv\Scripts\python.exe -m dermadose demo --model mesh --out resultados/demo --stage skin_dose
```

Abre `resultados/demo/mapa_3d_interactivo.html` en el navegador; la PSD y la trazabilidad están en `resultados/demo/auditoria/resultados.json.gz`.

## Ejecutar un caso

La aplicación local se abre con `EJECUTAR_DERMADOSE.bat`. En Resultados se pueden
comparar casos, consultar la dosis acumulada y mover al paciente desde el visor
integrado ([guía de la entrega 5](docs/aplicacion_entrega5.md)).

En Perfiles se pueden consultar los equipos distribuidos y crear, duplicar, importar
y editar perfiles propios con validación e historial
([guía del editor de perfiles](docs/aplicacion_perfiles.md)).
La lista incluye las copias de los casos y permite comparar perfiles.

La aplicación se abre en **Salas**, donde se puede asociar una configuración común a cada angiógrafo e importar
exportaciones de RDSR por lotes ([guía de salas](docs/aplicacion_salas.md)).

Prepara una carpeta con un RDSR DICOM y un solo JSON de equipo, copiado de [`equipos/`](equipos/) (el de Hemodinámica 1 o la plantilla rellenada). Para utilizar la superficie del paciente, añade un STL y su JSON homónimo exportados por DermaDose Surface.

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\ejemplo" --mesh patient
```

Los resultados se guardan, compactos, en la subcarpeta `resultados` del caso, y cada caso se añade a la base SQLite `dermadose.sqlite` de la carpeta que contiene los casos ([Resultados y base de datos](docs/resultados.md)). El visor 3D solo se genera con `--visor`; con `--visor-interactivo` (es lo que hace `EJECUTAR_EJEMPLO.bat`) se abre con el botón «Mover paciente» para desplazarlo sobre el tablero y recalcular ([Visor interactivo](docs/visor_interactivo.md)). Consulta [el ejemplo](examples/ejemplo/README.md) y la [guía de equipo](docs/configuracion.md).

Para una sala nueva basta con un perfil que declare el ángulo del ánodo y unas CHR medidas: el programa ajusta la filtración del tubo y calcula sus factores de retrodispersión (ver [Caracterizar el haz de una sala](docs/perfil_equipo.md#caracterizar-el-haz-de-una-sala)).

## DermaDose Surface para 3D Slicer

En Slicer, añade `slicer/DermaDoseSurface` a las rutas de módulos adicionales en **Edit → Application Settings → Modules** y reinicia. Abre **DermaDose → DermaDose Surface**, selecciona el volumen de TC, extrae y revisa el contorno y exporta el STL con su JSON. Conserva ambos juntos. La superficie exportada describe el contorno externo del TC.

## Colocación del paciente

La malla se sitúa con una sola cadena: TC (LPS) → tablero (origen en el borde de cabecera) → isocentro, con las lecturas de mesa de cada evento. Los eslabones que no se han medido (registro del TC en el tablero, referencia tablero–isocentro) los estima el lanzador con hipótesis explícitas que quedan en los resultados. Consulta [Sistemas de referencia](docs/sistemas_de_referencia.md) y la herramienta `python -m dermadose.calibrar_mesa` para caracterizar los movimientos de la mesa.

La retrodispersión puede repartirse con un núcleo calibrado con las mismas tablas de k_BS, que baja la dosis en los bordes del campo y la extiende a la piel vecina (opción `scatter_kernel`, desactivada por defecto; ver [Retrodispersión fuera del campo](docs/dispersion_fuera_campo.md)).

## Cómo calcula

El lector obtiene del RDSR el kerma de referencia, la geometría, la colimación y la calidad del haz por evento. El motor sitúa los haces y la superficie en un sistema común, busca la primera intersección con la piel, aplica las correcciones dosimétricas configuradas y acumula los eventos. El visor muestra el mapa acumulado y la ubicación del máximo. La colocación estimada mediante TC y RDSR depende de las hipótesis de anclaje y mesa.

## Qué contiene el resultado

Cada caso calculado deja `informe_dosimetrico.pdf`: una hoja resumen (identificación del procedimiento, equipo, indicadores registrados —PKA, Ka,r, tiempo de fluoroscopia, imágenes y series de adquisición— y estimación de la dosis en piel con la localización de la PSD, el mapa de la espalda y una valoración; seguimiento a partir de 3 Gy) y una hoja de informe dosimétrico (vistas de la piel, histograma dosis-área, evolución del Ka,r, y métricas) y una tercera hoja con los efectos tisulares por intervalo de dosis, la comparación con los niveles de referencia españoles (coronariografía o ICP, si se indica el tipo de procedimiento) y las referencias, con la escala de color del visor. El visor 3D (`mapa_3d_interactivo.html`, con `--visor`) tiene un botón para descargar ese mismo PDF. Para rehacerlo: `python -m dermadose.informe CARPETA_DEL_CASO/resultados` (admite `--paciente`, `--procedimiento` y `--medico`). La cabecera usa `device.institution` del perfil. Lo que el RDSR no trae (identificación del paciente, sexo, edad, tipo de procedimiento, profesional responsable…) se puede dar caso a caso con un `datos_informe.json` en la carpeta del caso; la plantilla está en [docs/datos_informe.json](docs/datos_informe.json). Lo que falte sale como «no consta».

`auditoria/resultados.json.gz` identifica la magnitud por su etapa: `max_air_kerma_gy` en `free_air` y `calibrated_air`, y `max_modeled_surface_dose_gy` en `skin_dose`, junto con `psd_point_definition` y `dose_medium`. El campo `psd_point_gy` se mantiene por compatibilidad con valor idéntico. La salida en agua no es dosis a una profundidad cutánea concreta. El bloque `performance` desglosa el tiempo por fases. `configuration_warnings` avisa de claves del JSON que el programa no utiliza.

## Estructura

```
equipos/              perfiles de equipo: Azurion de Hemodinámica 1 y plantilla para salas nuevas
dermadose/            el programa
  caso.py, lote.py      calcular un caso o una serie de casos
  perfil.py             comprobar o caracterizar un perfil de equipo
  calibrar_mesa.py      medir los movimientos de la mesa
  cli.py                orden general (python -m dermadose: demo, compare, ...)
  entrada/              RDSR, datos ausentes, perfil de equipo y configuración interna
  haz/                  calidad del haz, factores B y f, tablas espectrales, mesa y núcleo
  geometria/            haz, trazado de rayos, sistemas de referencia y colocación
  calculo/              motor de dosis y métricas
  salida/               informes, mapas y visor 3D
  estudios/             validación, sensibilidad, incertidumbre y convergencia
  data/                 tablas dosimétricas, perfil genérico, maniquíes y visor
slicer/DermaDoseSurface/  módulo de 3D Slicer para extraer la superficie del paciente
examples/             caso de ejemplo
docs/                 documentación técnica
tests/                pruebas; tests/data/ contiene perfiles en formato interno
```

Para contribuir, crea una rama y abre un PR. Ejecuta `python -m pip install -e ".[test]"` y `python -m pytest`. Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md). Incluye en el PR el caso reproducible y el efecto esperado. Usa casos sintéticos en GitHub y conserva los estudios de pacientes en el almacenamiento autorizado por el centro.
