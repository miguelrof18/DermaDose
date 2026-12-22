# Perfil de equipo (formato simplificado)

Un fichero JSON por angiógrafo y uso, con ocho bloques (el último, opcional). Cada perfil es completo e
independiente: si una misma sala necesita dos configuraciones (por ejemplo, la de la
sala y la que emula Radimetrics), se escriben dos perfiles enteros. Un perfil nunca
toma datos de otro ni del perfil genérico: lo que el cálculo necesita tiene que estar
escrito, y si falta algo el programa se detiene y dice qué campo es. Los campos que
pueden faltar son los marcados como opcionales en la tabla (por ejemplo, las distancias
del foco, que se leen del RDSR, o `table.reference`, que se estima). Los resultados
avisan de cada dato supuesto.

Un valor se puede escribir tal cual (`810`) o con su origen
(`{"value": 810, "source": "manual del equipo"}`). Sin `source`, el programa lo
trata como supuesto y lo lista en `configuration_warnings`.

Un campo en `null` equivale a no escribirlo. Las claves que empiezan por `_`
(por ejemplo `_ayuda`) son notas y se ignoran. La mesa se describe en tres bloques: `tabletop` (tablero), `mattress` (colchoneta) y `transmission` (modelo de atenuación).

Perfiles en [`equipos/`](../equipos): `azurion_hemodinamica_1.json` (ejemplo
completo, con el origen de cada dato) y `plantilla_equipo.json` (todos los
campos con su valor por defecto y una nota de ayuda; cópiela para una sala nueva).

| Bloque | Campo | Qué es | Si falta |
|---|---|---|---|
| `device` | `name`, `manufacturer`, `model`, `notes` | Identificación; el cálculo no depende de la marca. | Equipo genérico |
| `geometry` | `source_to_isocenter_mm` | Opcional. Las distancias foco–isocentro, foco–detector y foco–punto de referencia se leen de cada evento del RDSR (DCM 113748, 113750 y 113737); solo se ponen aquí si los RDSR del equipo no las traen. | Del RDSR |
| | `reference_point_from_isocenter_mm` | Punto de referencia de Ka,r medido desde el isocentro hacia el foco. | 150 (IEC 60601-2-43) |
| | `field_size_at` | `detector` o `isocenter`: dónde da el RDSR el tamaño del campo. | `detector` |
| | `collimation` | `rectangular` o `circular`. | `rectangular` |
| | `angle_signs` | `[±1, ±1]`: signo de los ángulos primario y secundario frente al convenio DICOM (+1: detector a la izquierda del paciente y hacia la cabecera). | `[1, 1]` |
| | `source_to_detector_mm` | Opcional, como la anterior (DCM 113750). | Del RDSR |
| `beam` | `anode_angle_deg` | Ángulo del ánodo, de la placa del tubo o del manual de servicio. No se ajusta. | 12 |
| | `fixed_filtration_mm_al` | Filtración fija total equivalente en Al. Si se da, se usa tal cual. | Se ajusta a `hvl_measured` si el perfil las trae (con SpekPy y el ángulo, o con las CHR de la tabla 3 de Benmakhlouf). Sin CHR es un error, salvo con [factores por defecto](#factores-por-defecto) |
| | `al_with_cu_filter_mm` | Al que el equipo añade con cada filtro de Cu. | 0 |
| | `hvl_measured` | Lista de `{kvp, cu_mm, hvl_mm_al}`. Sin `fixed_filtration_mm_al`, las CHR sin Cu fijan el aluminio y las con Cu lo comprueban (ver [Caracterizar el haz de una sala](#caracterizar-el-haz-de-una-sala)). Siempre se comparan con las tablas usadas; una diferencia mayor del 5 % da un aviso. | — |
| | `spectral_dataset` | Carpeta de tablas de B y f propias, relativa al perfil (la escribe `--caracterizar --tablas`). | Una del paquete con el mismo ánodo y Al; si no hay, se generan para el tubo y se guardan en caché (requiere SpekPy) |
| `calibration` | `cf` | Número, o lista `[{kvp, cf}]`. | 1,0 |
| `table` | `size_mm` | Largo, ancho y espesor del tablero. Si `tabletop.thickness_mm` existe, el espesor de la mesa es ese, también para la geometría. | `[2500, 500, 30]` |
| | `readings_to_motion` | Matriz 3 × 3; columnas: lecturas longitudinal, lateral y altura (DCM 113751–113753). Se mide con `python -m dermadose.calibrar_mesa` (ver [Sistemas de referencia](sistemas_de_referencia.md)). | Identidad |
| | `reference` | `{isocenter_on_table_mm, readings_mm}`: el isocentro en el tablero para unas lecturas. Ejes del tablero: izquierda del paciente, abajo y cabecera, con origen en el centro del borde de cabecera de la cara superior; la segunda componente es positiva si el isocentro queda por debajo de la cara superior del tablero (en Hemodinámica 1, +155 mm con la lectura de altura 887, porque el tablero está a la altura del isocentro con la lectura 732). | Se estima (técnica isocéntrica) |
| | Selección de la familia de aluminio | Con `benmakhlouf_2011`, si el Al fijo más el añadido queda fuera de las familias aplicables, se usa automáticamente la más próxima que cubra la tensión, el cobre y el campo del evento. La familia usada queda en la auditoría. | Automática |
| | `tabletop` | Tablero: `thickness_mm`, espesor equivalente de carbono macizo (mm; 3 a 6 en tableros comerciales, no el grosor físico del sándwich), que es también el espesor de la mesa en la geometría; `density_g_cm3`, densidad de ese carbono (1,78 g/cm³, valor de Bayer). | 1,78 g/cm³ |
| | `mattress` | Colchoneta: `thickness_mm`, espesor sin carga (mm; 0 si no hay; la colchoneta se considera rígida: el paciente queda sobre todo su espesor; `--espesor-colchoneta-mm` lo cambia en un cálculo); `density_g_cm3`, densidad de la espuma sin comprimir (0,05 si falta); `material` (`polyurethane`). `attenuates` (true por defecto): con false la colchoneta no atenúa y solo cuenta su espesor para colocar al paciente (perfil de emulación de Radimetrics). | 50 mm |
| | `transmission` | `model`: `chr` (atenuación exponencial según la CHR de cada evento y el camino 1/cos θ, con el tablero y la colchoneta anteriores) o `delorenzo` (ajuste genérico de DeLorenzo et al., 2018, sin datos de la sala). Si se mide la transmisión con haz perpendicular, `t0` a `kvp` y `cu_mm`: sustituye a `tabletop.thickness_mm` y ya incluye la colchoneta. Solo una `t0` medida, con su origen, cuenta como transmisión caracterizada. | `chr` |
| `patient` | `shoulders_from_head_edge_mm` | Distancia del borde de cabecera del tablero a la parte superior de los hombros del maniquí (mm). El maniquí queda centrado y apoyado en la colchoneta por el punto más posterior de la espalda. Con los pies primero, los pies en el borde. `phantom_anchor` y `head_from_head_edge_mm` de perfiles antiguos se ignoran. `--distancia-hombros-mm` la cambia en un cálculo. | 300 mm |
| `dosimetry` | `surface_factors` | `spectral` (tablas del espectro del tubo), `benmakhlouf_chr` (tabla 3 de Benmakhlouf et al. buscada por la CHR medida y el lado del campo) o `benmakhlouf_2011` (tabla 3 buscada por kV, Al y Cu). | `spectral` si el perfil trae el ángulo y `hvl_measured` sin aluminio fijo y SpekPy está instalado; en cualquier otro caso, `benmakhlouf_2011` |
| | `scatter_kernel` | `false`, `true` o `{enabled, shape, margin_mm, grid_mm, length_cm}` (el objeto con `"enabled": false` deja el núcleo apagado y sus opciones a la vista; `--dispersion-fuera-campo` lo enciende en un cálculo y conserva esas opciones): reparte la retrodispersión con un núcleo calibrado con las mismas tablas (bordes del campo y piel vecina). Ver [Retrodispersión fuera del campo](dispersion_fuera_campo.md). | `false` |
| `default_factors` | `cf`, `table_transmission`, `backscatter`, `water_air`, `always` | Opcional. Factores constantes introducidos a mano para una sala sin caracterizar o como reserva. Ver [Factores por defecto](#factores-por-defecto). | No se usan |

La colocación automática usa la postura codificada en el RDSR. Si falta, supone decúbito supino con cabeza primero (HFS) y registra la suposición. En perfiles antiguos que indiquen `patient.posture`, ese valor se usa cuando falta la postura del RDSR.

Comprobar un perfil y ver la configuración interna que genera:

```
python -m dermadose.perfil equipos/azurion_hemodinamica_1.json [--interno]
```

Al cargarse, el perfil se traduce a la configuración interna (la de
`docs/configuracion.md`), que se guarda en `configuracion_efectiva.json`. Los
perfiles en formato interno siguen funcionando.

## Factores por defecto

```json
"default_factors": {"cf": 1.0, "table_transmission": 0.8, "backscatter": 1.47, "water_air": 1.03, "always": false}
```

Cada factor escrito se usa en tres casos:

1. **Falta el dato.** Sin `calibration.cf` se usa `cf`. Sin filtración fija ni CHR se usan
   `backscatter` y `water_air`, y también `table_transmission`, porque el modelo de la mesa
   necesita la CHR.
2. **Falla el cálculo.** Si el haz no se puede caracterizar, vale para todos los eventos. Si solo
   un evento queda fuera de las tablas (tensión, cobre, campo) o no trae kVp o filtración, el
   valor por defecto entra solo en ese evento; los demás no cambian.
3. **`"always": true`.** Los escritos sustituyen a los del perfil en todos los eventos.

Los que están en `null` no se usan: sin ellos, lo que falta sigue siendo un error. `backscatter`
y `water_air` se dan juntos. Límites: transmisión hasta 1, retrodispersión de 1 a 2 y conversión
de 0,9 a 1,2.

Son constantes, así que pierden lo que las tablas sí describen. La transmisión no baja en las
proyecciones oblicuas. La retrodispersión no cambia con el haz ni con el campo: frente a 1,47, la
tabla 3 de Benmakhlouf va de −15 % a +11 % entre 50 y 120 kV, 0 y 0,9 mm de Cu y campos de 10 a
25 cm (3,1 mm Al). El presupuesto de incertidumbre lo recoge cuando se usan en todos los eventos.
Con retrodispersión constante el núcleo de dispersión no se puede calibrar: en esos eventos se
desactiva, salvo que se declare `scatter_kernel.length_cm`.

Los valores del botón del editor son orientativos: B y f salen de esa tabla para 80 kV, 3,1 mm Al,
0,2 mm Cu y un campo de 15 cm; la transmisión 0,8 es un supuesto y la calibración 1 es no corregir.

El uso queda en `configuration_warnings`, `assumptions`, `default_factors` (resumen y por evento)
de los resultados y en una nota de la hoja II del informe PDF.

## Caracterizar el haz de una sala

Con el ángulo del ánodo y unas CHR medidas, el programa obtiene la calidad del
haz de la sala y calcula los factores de retrodispersión (B) y de conversión
agua–aire (f) de ese tubo:

```json
"beam": {
  "anode_angle_deg": {"value": 12, "source": "placa del tubo"},
  "al_with_cu_filter_mm": {"value": 1.0, "source": "RDSR"},
  "hvl_measured": [
    {"kvp": 60, "cu_mm": 0, "hvl_mm_al": 2.9}, {"kvp": 80, "cu_mm": 0, "hvl_mm_al": 3.8},
    {"kvp": 100, "cu_mm": 0, "hvl_mm_al": 4.7}, {"kvp": 120, "cu_mm": 0, "hvl_mm_al": 5.5},
    {"kvp": 80, "cu_mm": 0.4, "hvl_mm_al": 7.3}
  ]
}
```

1. **Aluminio fijo.** Si el perfil no declara `fixed_filtration_mm_al`, se busca
   el aluminio (0,5–12 mm) con el que SpekPy, con ese ánodo, reproduce las CHR
   medidas sin Cu. Se minimiza la media, por tensión, de (CHR modelo/CHR medida − 1)²;
   las lecturas repetidas a una misma tensión se promedian antes, de modo que
   cada tensión pesa igual.
2. **Comprobación.** Las CHR con Cu no entran en el ajuste; se calculan con el
   aluminio ajustado más `al_with_cu_filter_mm`. Una diferencia de más del 5 %
   en cualquier CHR da un aviso; de más del 10 %, el cálculo se detiene: suele
   ser un filtro mal declarado o un ángulo equivocado.
3. **Tablas.** Con el aluminio fijo y el ángulo se calculan B y f para 11
   tensiones (40–125 kV), 7 espesores de Cu (0–0,9 mm), 5 lados de campo
   (5–35 cm) y las dos familias de Al (sin filtro y con el Al del filtro de Cu),
   con la respuesta monoenergética de Benmakhlouf et al. (ec. 13). La misma CHR
   alimenta la transmisión de la mesa (`table.transmission`).
4. **Caché.** El ajuste y las tablas se guardan en `~/.dermadose/tablas_espectrales`
   (o en la carpeta de la variable `DERMADOSE_CACHE`), identificados por un
   resumen SHA-256 del ángulo, las familias de Al, la rejilla y la versión de
   SpekPy. Solo se calculan la primera vez.
5. **Trazabilidad.** `resultados.json` guarda en `beam_characterization` el
   origen del aluminio (ajustado, declarado o supuesto), el ángulo y su fuente,
   cada CHR con su papel (ajuste o comprobación) y su residuo, la carpeta de las
   tablas y la huella de su CSV; `surface_factor_dataset` guarda los metadatos de
   las tablas.

Para preparar el perfil de una sala nueva una sola vez:

```
python -m dermadose.perfil perfil_sala2.json --caracterizar [--salida perfil.json] [--tablas tablas_sala2]
```

Muestra el ajuste y la comparación con cada CHR y escribe una copia del perfil
(`perfil_sala2_caracterizado.json` por defecto) con el aluminio ajustado y su
procedencia, de modo que las ejecuciones siguientes no vuelvan a ajustar. Con
`--tablas` copia además las tablas a esa carpeta y las declara en
`beam.spectral_dataset`, para llevarlas a un ordenador sin SpekPy.

Generar las tablas requiere SpekPy (`python -m pip install -e ".[spectral]"`).

### Si falta algo

Con CHR medidas, los factores que no se puedan calcular para el tubo pasan a ser
los de la tabla 3 de Benmakhlouf et al., con un aviso en `configuration_warnings`.
Sin CHR ni aluminio fijo el cálculo se detiene, salvo que el perfil tenga
[factores por defecto](#factores-por-defecto).

| Situación | Factores | Aluminio fijo |
|---|---|---|
| Sin CHR, con aluminio fijo | Tabla 3 de Benmakhlouf | El declarado |
| Sin CHR ni aluminio fijo | Los factores por defecto del perfil; si no hay, error | — |
| CHR sin ángulo del ánodo, o `surface_factors = "benmakhlouf_2011"` | Tabla 3 de Benmakhlouf | Estimado con las CHR que da la propia tabla (2,5–5,1 mm), interpolando entre familias |
| `surface_factors = "benmakhlouf_chr"` | Tabla 3 de Benmakhlouf buscada por CHR y lado del campo | No se necesita: la CHR de cada evento se interpola en kV y Cu entre las `hvl_measured`, que también dan la CHR de la atenuación de la mesa |
| Ángulo y CHR, pero sin SpekPy o con CHR que no se reproducen (más del 10 %) | Tabla 3 de Benmakhlouf | Estimado con las CHR de la tabla |
| CHR que tampoco reproduce la tabla | Tabla 3 de Benmakhlouf | 3,1 mm (supuesto) |
| Ángulo y CHR, con SpekPy | Tablas del espectro del tubo | Ajustado con SpekPy |

La tabla 3 solo tiene aluminio total de 2,5 a 5,1 mm y no todos los filtros de
Cu en cada familia (con 4,1 mm, hasta 0,2 mm de Cu; con 5,1 mm, sin Cu). Si el
aluminio fijo más el que acompaña al Cu queda fuera, los eventos con ese filtro
se detienen por estar fuera del dominio de la tabla; el aviso del perfil lo
anticipa. Con SpekPy y el ángulo del ánodo no ocurre.

`--caracterizar` sí exige el ángulo y SpekPy, y se detiene con el motivo si el
ajuste no reproduce las CHR.

### Qué medir

- **CHR sin Cu a tres o cuatro tensiones** (60, 80, 100 y 120 kV): es el mínimo
  para el ajuste (dos tensiones distintas como mínimo; con menos de tres, aviso).
- **Al menos una CHR con cada filtro de Cu** que use la sala: comprueban el
  ajuste y el Al declarado de los filtros.
- **Condiciones:** al aire, en modo servicio, con kV fijo, sin control
  automático y con el filtro declarado; se recomienda medir también el kV real.
  Un multímetro de estado sólido da la CHR con su propio algoritmo; la curva de
  atenuación con cámara de ionización y láminas de Al en haz estrecho es la
  referencia.
- **Ángulo del ánodo:** de la placa del tubo o del manual de servicio. Con solo
  CHR, el ángulo y el aluminio no se pueden separar: los dos endurecen el haz de
  forma parecida, de modo que un ángulo equivocado se compensaría con un
  aluminio equivocado.

## Datos que faltan en el RDSR

Si un evento no trae un dato, el programa sigue este orden y deja la sustitución
en la calidad del evento (`eventos.csv`), en `original` y en `assumptions` del
resumen:

| Dato | 1.º | 2.º | 3.º |
|---|---|---|---|
| Distancia foco–punto de referencia (DCM 113737) | Definición del punto de referencia del propio RDSR (DCM 113780, en el evento o en el bloque acumulado). Códigos de DCID 10025 que fijan una distancia: 113860 (SOD − 150 mm), 113861 (SID − 300 mm), 113941 (SID), 113965 (1000 mm); también el texto equivalente y el de Philips «15cm below BeamIsocenter». | Eventos vecinos con la misma geometría (solo con `research_policy.allow_research_assumptions`). | `geometry.reference_point_from_isocenter_mm` del perfil. |
| Colimación (113788, 113789 y 113790) | Área en el punto de referencia = KAP/Ka,r (haz uniforme), llevada al plano de `field_size_at` con el inverso del cuadrado; cuadrado o círculo según `collimation`. | — | — |

Un valor presente pero inválido (cero o negativo) no se sustituye. Si falta un
solo lado de la colimación, o faltan KAP o Ka,r, el cálculo se detiene. En los
eventos con el campo estimado, el control KAP/área deja de ser independiente y
se marca así en `irp_verification`.


### Benmakhlouf por CHR (`benmakhlouf_chr`)

La tabla 3 de Benmakhlouf et al. (2011) solo tabula unos pocos haces (2,5, 3,1, 4,1 y 5,1 mm de Al, con pocos filtros de Cu). Buscarla por kV, Al y Cu (`benmakhlouf_2011`) falla con haces que no están en ella: en el Azurion de Hemodinámica 1 (4,27 mm de Al fijo y 1 mm de Al con cada filtro de Cu) ningún haz con cobre está tabulado. Con `benmakhlouf_chr`:

- La CHR de cada evento se interpola linealmente en kV, para cada filtro de Cu medido, y linealmente en Cu entre filtros, a partir de `beam.hvl_measured`. Fuera de las tensiones medidas se prolonga linealmente, con la pendiente de las dos tensiones extremas, hasta 10 kV (con medidas de 60 a 120 kV, de 50 a 130 kV: la escopia del Azurion llega a 55 kV), y queda anotado en la auditoría de cada evento; más allá, o fuera de los filtros de Cu medidos, el cálculo se detiene.
- k_BS y k_f se interpolan linealmente en la CHR para cada lado de campo tabulado (los haces de la tabla con la misma CHR se promedian) y después linealmente en el lado (cuadrado de igual área). La tabla cubre CHR de 1,78 a 12,48 mm Al; fuera, el cálculo se detiene. Un lado de campo fuera de 5–35 cm se acota al más próximo y queda anotado en la auditoría.
- La atenuación de la mesa y la colchoneta usan esas mismas CHR medidas.
- No necesita SpekPy ni el ángulo del ánodo.

En los 6 RDSR de Hemodinámica 1, la PSD queda entre un 0,0 % y un 2,0 % por debajo de la del modelo espectral (mediana 1,1 %).
