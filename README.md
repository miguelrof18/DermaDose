# DermaDose

DermaDose estima la distribución de dosis de entrada sobre una superficie cutánea y su máximo (PSD) en procedimientos intervencionistas. Es un programa de investigación sin validación clínica.

## Instalación en Windows

Se hace una sola vez. Hacen falta **Python 3.10 o posterior** y, para poder actualizar, **Git**.

1. **Python.** Descárgalo de [python.org](https://www.python.org/downloads/windows/) e instálalo marcando **«Add python.exe to PATH»**. Comprueba en PowerShell que responde `python --version`. Si se abre la Microsoft Store o sale «no se encontró Python», desactiva sus alias en *Configuración → Aplicaciones → Configuración avanzada de aplicaciones → Alias de ejecución de aplicaciones* (`python.exe` y `python3.exe`). Los lanzadores encuentran Python aunque no esté en el PATH si se instaló para el usuario desde python.org.
2. **Git.** `winget install --id Git.Git -e` o [git-scm.com](https://git-scm.com/download/win). Después, cierra y vuelve a abrir PowerShell y comprueba `git --version`.
3. **Descargar DermaDose.** En la carpeta donde lo quieras (por ejemplo, el Escritorio):

   ```powershell
   cd $env:USERPROFILE\Desktop
   git clone https://github.com/miguelrof18/DermaDose.git
   ```

   También se puede descargar como ZIP (botón **Code → Download ZIP**), pero así no se actualiza con `git pull`.
4. **Instalar el programa.** Haz doble clic en `EJECUTAR_DERMADOSE.bat`. La primera vez crea el entorno `.venv` e instala DermaDose y sus dependencias (necesita Internet y tarda unos minutos); después abre la aplicación. A mano sería:

   ```powershell
   cd $env:USERPROFILE\Desktop\DermaDose
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e .
   ```

   Opcional: para los factores espectrales y caracterizar el haz de una sala, `.\.venv\Scripts\python.exe -m pip install spekpy==2.5.4`.

## Usar la aplicación

Doble clic en **`EJECUTAR_DERMADOSE.bat`**. Se abre el navegador en `http://127.0.0.1:8765/` (solo accesible desde este ordenador). Para salir, cierra la ventana negra de la consola.

La primera vez se elige la **carpeta de trabajo**: la carpeta que contiene **una subcarpeta por caso**, no la carpeta de un caso. Ahí se guardan también la base `dermadose.sqlite` y las carpetas internas de la aplicación (`_salas`, `_perfiles_casos`, `_dermadose_app`). Conviene que esté fuera del repositorio:

```
C:\Users\<usuario>\Desktop\Casos_DermaDose\     ← carpeta de trabajo
    paciente01\   RDSR (.dcm) + perfil del equipo (.json) [+ datos_informe.json] [+ STL y JSON de la superficie]
    paciente02\
```

- **Casos:** crear un caso, elegir RDSR, perfil y superficie (maniquí ICRP o TC del paciente) y calcular.
- **Salas:** una configuración común por angiógrafo e importación por lotes de exportaciones del PACS. La configuración de una sala tiene fecha de vigencia: para importar estudios antiguos debe empezar antes de su fecha ([guía de salas](docs/aplicacion_salas.md)).
- **Perfiles:** consultar los equipos distribuidos y crear, duplicar o editar perfiles propios con validación ([guía del editor](docs/aplicacion_perfiles.md), [perfiles avanzados y lote](docs/aplicacion_perfiles_lote.md)).
- **Resultados:** tabla de casos, informes, mapa 3D, mover al paciente y recalcular, dosis acumulada y comparación ([guía](docs/aplicacion_entrega5.md), [informes](docs/aplicacion_informes.md)).

## Calcular un caso desde la línea de órdenes

La carpeta del caso debe tener **un** RDSR con extensión `.dcm` y **un** perfil del equipo (copia completa de uno de [`equipos/`](equipos/), o la plantilla rellenada); opcionalmente `datos_informe.json` ([plantilla](docs/datos_informe.json)) y la superficie del paciente (STL y su JSON homónimo de DermaDose Surface).

```powershell
cd $env:USERPROFILE\Desktop\DermaDose
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --config equipo_azurion.json --mesh auto --visor-interactivo
```

- `--config` es el **nombre** del perfil dentro de la carpeta del caso (solo hace falta si hay más de uno).
- `--mesh auto` usa el maniquí ICRP adecuado; `--mesh patient`, la superficie del TC de la carpeta.
- `--visor-interactivo` abre el visor 3D con «Mover paciente» para desplazarlo sobre el tablero y recalcular ([visor interactivo](docs/visor_interactivo.md)); `--visor` solo genera el visor.

Los resultados quedan en `resultados/` dentro de la carpeta del caso y el caso se añade a `dermadose.sqlite` de la carpeta que la contiene ([resultados y base de datos](docs/resultados.md)). `EJECUTAR_EJEMPLO.bat` hace lo mismo preguntando la carpeta (por defecto `examples\ejemplo`, a la que hay que añadir un RDSR). Para una sala nueva basta con un perfil que declare el ángulo del ánodo y unas CHR medidas ([caracterizar el haz de una sala](docs/perfil_equipo.md#caracterizar-el-haz-de-una-sala)); consulta también la [guía de equipo](docs/configuracion.md).

Sin datos propios, una demostración sintética:

```powershell
.\.venv\Scripts\python.exe -m dermadose demo --model mesh --out resultados/demo --stage skin_dose
```

## Actualizar

```powershell
cd $env:USERPROFILE\Desktop\DermaDose
git pull
.\.venv\Scripts\python.exe -m pip install -e .
```

Después cierra la aplicación (su consola) y vuelve a abrirla; si el navegador muestra la versión anterior, recarga con Ctrl+F5. Si descargaste el ZIP, conviértelo una vez en repositorio desde su carpeta: `git init`, `git remote add origin https://github.com/miguelrof18/DermaDose.git`, `git fetch origin`, `git checkout -B main origin/main --force` y `git branch --set-upstream-to=origin/main main` (se conservan `.venv` y los datos que no son del repositorio).

## Problemas frecuentes

| Mensaje | Solución |
| --- | --- |
| «no se encontró Python; ejecutar sin argumentos para instalar desde el Microsoft Store…» | Instala Python (paso 1) o desactiva los alias de la Microsoft Store. |
| «git no se reconoce como nombre de un cmdlet» | Instala Git (paso 2) y abre una PowerShell nueva. Si sigue, está en `%LOCALAPPDATA%\Programs\Git\cmd`: añádelo al PATH. |
| «fatal: not a git repository» | La carpeta viene de un ZIP: conviértela en repositorio (ver *Actualizar*). |
| La aplicación dice «No hay casos para mostrar» | La carpeta de trabajo elegida es la de un caso: elige la carpeta que la contiene. |
| «No hay una configuración de sala vigente para la fecha del procedimiento» | La vigencia de la configuración de la sala empieza después del estudio: crea o edita una configuración con una fecha anterior. |
| El RDSR no aparece | Debe terminar en `.dcm` y estar directamente en la carpeta del caso (activa *Vista → Extensiones de nombre de archivo* en el Explorador). |
| «configuración de equipo: archivo no disponible» | Con `--config`, escribe solo el nombre del perfil, no su ruta. |
| Falla `pip install` | Comprueba la conexión a `pypi.org` (proxy del hospital) y que la versión de Python tenga paquetes publicados; con problemas, usa Python 3.12. |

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
