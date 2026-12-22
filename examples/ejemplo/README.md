# Preparar un caso

Esta carpeta trae los dos perfiles del Azurion de Hemodinámica 1, pero **ningún RDSR**: hay que aportarlo. `equipo_azurion.json` es la copia del perfil de la sala y `equipo_azurion_radimetrics.json`, la del que emula Radimetrics; los originales están en [`equipos/`](../../equipos/README.md).

1. Instala DermaDose según el [README principal](../../README.md).
2. Crea una carpeta para el caso, por ejemplo `C:\casos\ejemplo`, con:
   - un único RDSR DICOM (`.dcm`);
   - un perfil de equipo (`.json`);
   - si quieres usar la superficie del paciente, el STL y el JSON homónimo que exporta DermaDose Surface;
   - si el RDSR no trae los datos del paciente, [`datos_informe.json`](../../docs/datos_informe.json).
3. Abre `EJECUTAR_EJEMPLO.bat` y escribe la ruta de la carpeta, o desde la raíz del repositorio:

```powershell
.\.venv\Scripts\python.exe -m dermadose.caso "C:\casos\ejemplo" --mesh auto
```

Con `--prepare-only` solo se comprueban las entradas. Los resultados quedan en la subcarpeta `resultados` ([qué contiene](../../docs/resultados.md)); añade `--visor` para generar también el mapa 3D.
