# Resultados de cada caso y base de datos común

Desde la versión 0.21.0 cada caso deja sus resultados en `CASO/resultados/`, compactos
(unos 5 MB por caso con la TC del paciente, frente a más de 100 MB antes):

| Fichero | Contenido |
|---|---|
| `informe_dosimetrico.pdf` | Informe para la historia clínica |
| `resumen.json` | Métricas principales en un nivel (la fila del caso en la base) |
| `eventos.csv` | Un evento por fila: Ka,r, PKA, dosis máxima y dosis en el punto de la PSD |
| `histograma_dosis_area.csv` | Histograma dosis-área acumulado: área que recibe al menos cada nivel de dosis (también en la tabla `hda` de la base y en `figuras/histograma_dosis_area.png`) |
| `mapa_dosis.npz` | Mapa acumulado (float32) y malla (vértices y caras); `dermadose.salida.archivos.cargar_mapa` recupera puntos, normales y áreas |
| `figuras/` | `mapa_3d.png`, `histograma_dosis_area.png` |
| `auditoria/` | `resultados.json.gz` (todas las métricas, hipótesis y trazabilidad), `configuracion_efectiva.json`, `seleccion_entrada.json`, `diagnostico_geometria.json` |
| `mapa_3d_interactivo.html` | Solo con `--visor` (hasta 70 MB) |

Ya no se guardan los mapas de cada evento, `RESUMEN.md` ni `mapa_2d.png`.

## Base SQLite

Al terminar, `dermadose.caso` añade el caso a `dermadose.sqlite`, en la carpeta que contiene
las carpetas de los casos (o en `--base RUTA`). Si el caso ya estaba, se sustituye. La
identidad del caso es el nombre de su carpeta; la base no guarda nombres ni NHC.

- `casos`: una fila por caso (sexo, edad, peso, talla, procedimiento, región, equipo,
  superficie usada, modelo de mesa, PSD y localización, Ka,r, PKA, tiempo de escopia,
  eventos, series, imágenes, áreas ≥ 1, 2, 3 y 5 Gy, dosis media, D2/D5/D10, integral
  dosis-área, nivel de seguimiento superado y huellas de RDSR, malla y perfil).
- `eventos`: una fila por evento (tipo, hora, kV, Cu, ángulos, campo, Ka,r, PKA, dosis
  máxima y dosis en el punto de la PSD).
- `hda`: histograma dosis-área acumulado de cada caso.
- Vista `v_seguimiento`: casos que superan algún nivel de seguimiento.

Se abre con `sqlite3`, DB Browser for SQLite, Excel (vía ODBC) o pandas:

```python
import sqlite3, pandas as pd
con = sqlite3.connect("CASOS/dermadose.sqlite")
pd.read_sql("SELECT procedimiento, COUNT(*) n, AVG(psd_gy) psd_media FROM casos GROUP BY procedimiento", con)
```

Para rehacer la base con todos los casos de una carpeta, pasar antes los resultados
antiguos a la organización compacta y exportar CSV:

```
python -m dermadose.base CARPETA_DE_CASOS --compactar --csv
```

`--compactar` borra el visor HTML y los mapas por evento de los casos antiguos; conserva el
CSV del histograma dosis-área.
