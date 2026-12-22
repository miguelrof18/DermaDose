# DermaDose

DermaDose calcula la distribución de dosis en la piel del paciente y su máximo (PSD, *peak skin dose*) en procedimientos intervencionistas guiados por fluoroscopia. Parte del informe estructurado de dosis (RDSR) del angiógrafo, reconstruye la geometría de cada evento de irradiación y acumula la dosis sobre un maniquí de malla de la ICRP o sobre la superficie del propio paciente. No depende del fabricante del equipo.

> **Programa de investigación sin validación clínica.** No debe usarse para tomar decisiones sobre un paciente.

## Qué hace

- **Calcula por salas:** importa carpetas de RDSR de cada angiógrafo y las procesa en cola.
- **Mapa de dosis en 3D**, PSD puntual y en 1 cm², áreas por nivel de dosis y dosis acumulada de un paciente.
- **Informe dosimétrico en PDF** de cada procedimiento.
- **Perfiles de equipo editables**, con las medidas de la sala o, si no está caracterizada, con factores escritos a mano.
- **Base de datos SQLite** con todos los procedimientos, sin nombres ni números de historia.

## Instalar y abrir (Windows)

1. Descarga el repositorio (**Code → Download ZIP** y descomprímelo, o `git clone`), mejor en una carpeta fuera de OneDrive, por ejemplo `C:\DermaDose`.
2. Doble clic en **`INSTALAR_DERMADOSE.bat`**. Busca Python 3.10 o posterior y, si no lo hay, ofrece instalarlo. Crea el entorno `.venv`, instala las dependencias (unos minutos, con Internet) y ofrece un acceso directo en el escritorio.
3. Doble clic en **`EJECUTAR_DERMADOSE.bat`** o en el acceso directo. La aplicación se abre en el navegador.

`EJECUTAR_DERMADOSE.bat` comprueba el entorno cada vez y lo repara si hace falta: si se ha movido la carpeta, si se copió de otro ordenador o si una actualización trae dependencias nuevas. Para rehacerlo a mano: `INSTALAR_DERMADOSE.bat --recrear`.

## Primeros pasos

1. En **Perfiles**, crea el de tu angiógrafo a partir de la plantilla. Si aún no lo has caracterizado, rellena [Factores por defecto](docs/perfil_equipo.md#factores-por-defecto).
2. En **Salas**, crea una sala con ese perfil, pulsa **Importar RDSR** y calcula los procedimientos.
3. En **Resultados**, consulta la dosis, el informe PDF y el mapa 3D.

Guías: [la aplicación](docs/aplicacion.md) y [cálculo por salas](docs/aplicacion_salas.md). Toda la documentación, en [docs/](docs/README.md).

## Línea de órdenes

En PowerShell, desde la carpeta de DermaDose:

```powershell
# Demostración con datos sintéticos
.\.venv\Scripts\python.exe -m dermadose demo --model mesh --out resultados/demo --stage skin_dose

# Un caso: carpeta con un RDSR y un perfil de equipo
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\paciente01" --mesh auto
```

`--mesh auto` elige el maniquí por la edad, el sexo y el tamaño; `--mesh patient` usa el STL del paciente que esté en la carpeta. `EJECUTAR_EJEMPLO.bat` pide la carpeta de un caso, lo calcula y abre el visor interactivo ([cómo preparar la carpeta](examples/ejemplo/README.md)).

| Orden | Para qué |
|---|---|
| `python -m dermadose.lote` | Calcular varias carpetas de casos |
| `python -m dermadose.perfil` | Comprobar o caracterizar un perfil de equipo |
| `python -m dermadose.calibrar_mesa` | Medir los movimientos de la mesa |
| `python -m dermadose.informe` | Rehacer el informe PDF de un caso |
| `python -m dermadose.acumulado` | Dosis acumulada de un paciente |
| `python -m dermadose.base` | Reconstruir la base de datos |
| `python -m dermadose` | Estudios: convergencia, sensibilidad, incertidumbre, comparación con medidas |

Todas admiten `--help`. Los factores del espectro del propio tubo necesitan SpekPy: `.\.venv\Scripts\python.exe -m pip install -e ".[spectral]"`.

## Cómo calcula

Para cada evento, el programa lee del RDSR el kerma de referencia, la geometría, la colimación y la calidad del haz. Sitúa el haz y la superficie en un sistema común, busca la primera intersección con la piel y corrige el kerma por la distancia, la calibración, la transmisión de la mesa y la colchoneta, la retrodispersión y la conversión de aire a agua. Después suma todos los eventos.

- **Factores:** tablas de Benmakhlouf et al. (2011), directas, por CHR medida o ponderadas por el espectro del tubo ([perfil de equipo](docs/perfil_equipo.md)).
- **Superficie:** maniquíes de la ICRP 145 y 156 ([maniquíes](docs/maniquies.md)) o la TC del paciente, extraída con el módulo de 3D Slicer.
- **Colocación:** TC o maniquí → tablero → isocentro, con las lecturas de mesa de cada evento ([sistemas de referencia](docs/sistemas_de_referencia.md)). Lo que no se ha medido se estima y queda anotado.

La dosis es en agua en la superficie de entrada, sin asignarle una profundidad en la piel. Cada resultado guarda la configuración, los supuestos y los avisos con que se calculó ([resultados](docs/resultados.md)).

## Superficie del paciente con 3D Slicer

En Slicer, añade `slicer/DermaDoseSurface` en **Edit → Application Settings → Modules** y reinicia. Abre **DermaDose → DermaDose Surface**, elige el volumen de TC, revisa el contorno y exporta el STL con su JSON. Conserva los dos juntos en la carpeta del caso.

## Estructura del repositorio

```
INSTALAR_DERMADOSE.bat    preparar el entorno
EJECUTAR_DERMADOSE.bat    abrir la aplicación
EJECUTAR_EJEMPLO.bat      calcular una carpeta y abrir el visor
dermadose/                el programa
  app/                      aplicación local (servidor, cola e interfaz web)
  entrada/                  RDSR, datos ausentes, paciente y perfil de equipo
  haz/                      calidad del haz, retrodispersión, conversión y mesa
  geometria/                haz, trazado de rayos, colocación y maniquíes
  calculo/                  motor de dosis, métricas e incertidumbre
  salida/                   informe PDF, visor 3D, archivos y base de datos
  estudios/                 validación, sensibilidad, incertidumbre y convergencia
  data/                     tablas, maniquíes y plantillas del visor
equipos/                  perfiles de equipo y plantilla
slicer/                   módulo de 3D Slicer
herramientas/             entorno de Python y exportación de maniquíes
examples/                 cómo preparar un caso
docs/                     documentación
tests/                    pruebas
```

## Contribuir

Crea una rama y abre un PR. Antes, ejecuta las pruebas:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pytest
```

Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md). **No subas nunca datos de pacientes:** este repositorio es público. Usa casos sintéticos y deja los RDSR, las TC y las bases de datos en el almacenamiento autorizado por el centro.
