# Retrodispersión en los bordes y fuera del campo

Opción `scatter_kernel`, desactivada por defecto. Solo cambia la etapa `skin_dose`.

## Qué cambia

Sin la opción, cada cara irradiada recibe

    D = k_f · k_BS · P

con P el kerma incidente libre en aire (Ka,r × inverso del cuadrado × CF × perfil × mesa)
y k_BS el factor de retrodispersión del centro de un campo cuadrado de la misma área.
Fuera del campo la dosis es cero y en el borde vale lo mismo que en el centro.

Con la opción:

    D(p) = k_f · [ P(p) + S(p) ]
    S(p) = a · ∫ P(q) · g(|p − q|) dA_q
    g(r) = exp(−r/λ) / (2π λ r)          (∫ g dA = 1)

La retrodispersión S se reparte con un núcleo radial: baja hacia el borde, sigue
fuera del campo y se suma donde dos campos se tocan o se solapan.

## Cómo conviven el núcleo y las tablas de k_BS

Las tablas no se sustituyen: calibran el núcleo.

| Pieza | Qué da | Con la opción |
|---|---|---|
| SpekPy (tablas derivadas) | Calidad del haz de cada evento | Igual |
| Tablas k_BS y k_f (Benmakhlouf 2011 o derivadas con SpekPy) | Cuánta retrodispersión hay en el centro de un campo cuadrado de cada lado, y el paso aire–agua | Igual: fijan λ, la amplitud a y k_f |
| Núcleo g | Dónde cae la retrodispersión | Nuevo |

- **λ** se ajusta, para la calidad de haz de cada evento (kV, Cu, Al), a la curva k_BS(lado)
  de las tablas activas: k_BS(s) − 1 = B · F(s, λ), con F la fracción del núcleo que cae
  dentro de un cuadrado de lado s centrado. Si la tabla no depende del tamaño de campo
  (un BSF constante), hay que declarar `length_cm`.
- **a** se fija en cada evento para que, en el centro de un campo uniforme del tamaño del
  evento (a la profundidad mediana de la piel irradiada), S = (k_BS − 1) · P con el k_BS
  de la tabla. Así no hay doble conteo: k_BS ya no se multiplica aparte.
- **k_f** se aplica al primario cara a cara, como antes, y a la dispersión con su valor
  para el campo del evento.

### Ajuste a las tablas

La forma exp(−r/λ)/r reproduce las 991 curvas k_BS(lado) del paquete (Benmakhlouf 2011 y
las cuatro tablas derivadas con SpekPy) con un error máximo del 0,44 % en los lados
tabulados (5, 10, 20, 25 y 35 cm). Con una función de Lorentz el error llega al 1,9 %, y
con una gaussiana al 5 %. λ va de 1,9 a 5,8 cm (mediana de unos 4 cm). Ejemplo: 80 kV,
3,1 mm Al y 0,3 mm Cu dan λ = 4,11 cm y B = 0,593.

### Comprobación sobre agua plana

Campo de 10 × 10 cm en la piel, incidencia normal, 80 kV y 0,3 mm Cu
(`tests/data/equipos_internos/equipo_benmakhlouf_investigacion.json`; pruebas en `tests/test_scatter_kernel.py`).
Dosis relativa al centro:

| Punto | Sin núcleo | Con núcleo | Cálculo analítico del núcleo |
|---|---|---|---|
| Centro | 1 (k_BS = 1,438) | 0,9985 del valor sin núcleo | 1 |
| Borde (1,25 mm dentro) | 0,993 | 0,875 | 0,864 en el borde |
| Esquina | 0,99 | 0,80 | 0,790 |
| 2 cm fuera | 0 | 0,063 | 0,061 |
| 6 cm fuera | 0 | 0,014 | 0,014 |
| 10 cm fuera | 0 | 0,004 | 0,004 |

El 0,15 % del centro no depende de la malla (igual con 5, 2,5 y 1,25 mm): el primario baja
fuera del eje por el inverso del cuadrado y el núcleo lo recoge. La dosis integrada sobre la
piel sube un 9,5 % por la que cae fuera del campo.

Las medidas con película de Bednarek y colaboradores (2012) dan una caída de alrededor del
10 % en el borde y un 3 % del máximo a 6 cm. El núcleo da una caída algo mayor en el borde y
la mitad a 6 cm. La cola fuera del campo no la fijan las tablas (empiezan en 5 cm de lado):
su forma debe comprobarse con Monte Carlo o película antes de activar la opción por defecto.

## Cálculo por evento

1. P en las caras irradiadas, como siempre.
2. P × área de la cara proyectada perpendicular al haz se reparte sobre una rejilla
   cuadrada en el plano perpendicular al haz (coordenadas transversales a la profundidad
   de cada cara). Paso de rejilla: `grid_mm`, o la raíz del área mediana proyectada de las
   caras irradiadas, entre 2 y 10 mm.
3. Convolución por transformada de Fourier con el núcleo integrado en cada celda (la
   celda central y sus vecinas, de forma exacta o submuestreada).
4. La dispersión se lee en las caras irradiadas y en las caras receptoras: las que miran al
   foco y lo ven (mismo trazado de visibilidad que el primario), dentro de `margin_mm`
   alrededor del borde del campo.
5. D = k_f · (P + S) y se acumula como siempre.

Las caras receptoras de cada geometría se guardan con la caché de proyecciones. λ se ajusta
una vez por curva de k_BS distinta.

## Activarla

Perfil de equipo (formato simplificado):

```json
"dosimetry": {"surface_factors": "spectral", "scatter_kernel": true}
```

Configuración interna o perfil, con opciones:

```json
"scatter_kernel": {"enabled": true, "margin_mm": 100, "grid_mm": null, "length_cm": null}
```

Con `"enabled": false` el núcleo queda apagado y las opciones a la vista, como en el perfil del Azurion. `--dispersion-fuera-campo` (en `dermadose.caso` y `dermadose.lote`) lo enciende en un cálculo y conserva las opciones del perfil.

| Opción | Significado | Por defecto |
|---|---|---|
| `enabled` | Activa el núcleo | `true` si el bloque existe |
| `shape` | Forma del núcleo; solo `exponential_over_r` | `exponential_over_r` |
| `margin_mm` | Distancia al borde del campo hasta la que se calcula dispersión (0–300 mm) | 100 |
| `grid_mm` | Paso de la rejilla de convolución (0,5–20 mm) | Automático |
| `length_cm` | λ fija para todos los eventos; obligatoria si k_BS no depende del campo | Ajustada a las tablas |

Lanzador y lote: `--dispersion-fuera-campo`.

## Qué queda en los resultados

- `summary.scatter_kernel`: opciones, fórmula, intervalo de λ y residuo máximo del ajuste;
  `null` sin la opción.
- `events[i].scatter_kernel_per_sample`: λ, amplitud, k_BS y k_f de referencia, área y
  profundidad de referencia, paso de rejilla, receptores fuera del campo y caras que solo
  reciben dispersión.
- `factor_ranges_per_sample.scatter_over_primary`: S/P en las caras irradiadas.
- Una hipótesis más en `assumptions` y una componente sin cuantificar en `uncertainty`.

## Límites

- Distancias en el plano perpendicular al haz: sin corrección de oblicuidad ni de curvatura.
  En laterales y superficies muy curvas la distancia sobre la piel es mayor que la usada.
- Núcleo del agua semiinfinita, con la calidad del haz incidente; sin dependencia del
  espesor ni del material del paciente.
- Receptores limitados a la piel que ve el foco dentro del margen: la piel en sombra (bajo
  una mama, por ejemplo) no recibe dispersión.
- Sin dispersión hacia delante de la mesa ni de la colchoneta.
- Forma del núcleo en bordes y fuera del campo sin verificar con medida o Monte Carlo.

## Fuentes

- Benmakhlouf H, Bouchard H, Fransson A, Andreo P. Backscatter factors and mass
  energy-absorption coefficient ratios for diagnostic radiology dosimetry. Phys Med Biol
  2011;56:7179–7204, e informe SSM KS-ASF-201101-IR (tablas usadas).
- Vijayan S, Xiong Z, Rudin S, Bednarek DR. Calculation of the entrance skin dose
  distribution for fluoroscopically guided interventions using a pencil beam backscatter
  model. J Med Imaging 2017;4(3):031203 (convolución del primario con un núcleo de
  retrodispersión).
- Bednarek DR y colaboradores. Significance of including field non-uniformities such as
  the heel effect and beam scatter in the determination of the skin dose distribution.
  Proc SPIE 8313, 2012 (perfiles medidos con película).
