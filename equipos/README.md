# Perfiles de equipo

Un fichero JSON por sala. Describe la geometría del arco, el tubo y su haz, la
calibración del kerma, la mesa y la colchoneta, y los factores dosimétricos.

| Fichero | Qué es |
|---|---|
| `azurion_hemodinamica_1.json` | Philips Azurion 7 M20 de Hemodinámica 1, con el origen de cada dato. Escribe todas las opciones de la versión 1.0 (modelo de transmisión, densidad de la colchoneta, anclaje del maniquí, núcleo de retrodispersión…), aunque tengan el valor por defecto, con una nota `_opciones` o `_notas` donde hay alternativas. |
| `azurion_hemodinamica_1_radimetrics.json` | El mismo Azurion modelado como Radimetrics (Bayer): mesa de 5 mm de carbono sin colchoneta, hombros a 400 mm de la cabecera y sin calibración del Ka,r. Solo para comparar con Radimetrics, no para la dosis de referencia. |
| `emulacion_radimetrics.json` | «Emulación Radimetrics»: el anterior con el tablero de 30 mm configurado en Radimetrics y la atenuación de la mesa **por evento** (un factor por evento con el rayo central, `table.transmission.per_event`), como el factor de corrección del documento técnico de Bayer. Solo para comparar con Radimetrics. |
| `plantilla_equipo.json` | Plantilla para una sala nueva: todos los campos con su valor por defecto y una nota `_ayuda` en cada bloque. |

## Sala nueva

1. Copie `plantilla_equipo.json` con el nombre de la sala, por ejemplo `hemodinamica_2.json`.
2. Sustituya los valores por los de su equipo y añada a cada dato su origen
   (`{"value": 810, "source": "manual del equipo"}`). Lo que deje en `null` o borre
   toma el valor por defecto, y los resultados avisan de cada valor supuesto.
3. Compruébelo:

```powershell
python -m dermadose.perfil equipos/hemodinamica_2.json
```

Con el ángulo del ánodo y las CHR medidas, el programa ajusta la filtración del
tubo y calcula sus factores (`--caracterizar` lo deja hecho en el perfil). Qué es
cada campo, con qué se rellena y qué pasa si falta: [docs/perfil_equipo.md](../docs/perfil_equipo.md).

## Usarlo en un caso

Copie el perfil entero a la carpeta del caso, junto al RDSR. Cada perfil es completo
e independiente: no depende de ningún otro fichero y funciona en cualquier carpeta.
Para otra sala, u otra configuración de la misma, cree un perfil nuevo copiando uno
completo o partiendo de `plantilla_equipo.json`. Compruébelo con
`python -m dermadose.perfil <perfil.json>`.
