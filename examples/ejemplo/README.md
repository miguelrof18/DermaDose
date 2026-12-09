# Ejemplo

Esta carpeta trae dos perfiles del Azurion de Hemodinámica 1: el de la sala (`equipo_azurion.json`, que hereda de [`equipos/azurion_hemodinamica_1.json`](../../equipos/azurion_hemodinamica_1.json)) y el que emula Radimetrics (`equipo_azurion_radimetrics.json`, que hereda de [`equipos/azurion_hemodinamica_1_radimetrics.json`](../../equipos/azurion_hemodinamica_1_radimetrics.json)). `EJECUTAR_EJEMPLO.bat` pregunta cuál usar; desde la línea de órdenes se elige con `--config`. El RDSR y la superficie del paciente se aportan localmente; también puede ponerlos en esta carpeta y usar `EJECUTAR_EJEMPLO.bat`.

1. Instala DermaDose según el [README principal](../../README.md).
2. Crea una carpeta local, por ejemplo `C:\casos\ejemplo`, y añade un único RDSR DICOM del Azurion, una copia de `equipos/azurion_hemodinamica_1.json` (o de `equipos/azurion_hemodinamica_1_radimetrics.json`: su perfil base se busca en `equipos/`), el STL de la superficie y su JSON homónimo de DermaDose Surface.
3. Desde la raíz del repositorio, ejecuta:

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\ejemplo"
```

Puedes añadir `--prepare-only` para comprobar las entradas antes del cálculo.

Abre `resultados/mapa_3d_interactivo.html` en la carpeta local del caso. La configuración utiliza una referencia provisional de mesa y factores nominales para investigación.
