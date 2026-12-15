@echo off
setlocal
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
rem Fuera de un bloque ( ): %BASE_PY% se expande despues de que :find_python lo fije.
if exist "%PY%" goto venv_ready
call :find_python || goto python_missing
echo Creando el entorno de DermaDose en .venv con %BASE_PY% %BASE_ARGS%
"%BASE_PY%" %BASE_ARGS% -m venv .venv || goto error
:venv_ready
set PYTHONUTF8=1
"%PY%" -m pip show dermadose >nul 2>&1
if errorlevel 1 (
    echo Instalando DermaDose y sus dependencias. La primera vez tarda unos minutos.
    "%PY%" -m pip install -e . || goto install_error
)
"%PY%" -m dermadose.app || goto error
exit /b 0

:python_missing
echo No se encuentra Python 3.10 o posterior.
echo Instalelo desde https://www.python.org/downloads/windows/ y marque "Add python.exe to PATH".
echo Si ya lo tiene, desactive el alias de la Microsoft Store en Configuracion ^> Aplicaciones ^>
echo Configuracion avanzada de aplicaciones ^> Alias de ejecucion de aplicaciones.
pause
exit /b 1

:install_error
echo No se pudo instalar DermaDose. Compruebe la conexion a Internet (pypi.org) y el mensaje anterior.
pause
exit /b 1

:error
echo No se pudo abrir DermaDose. Revise el mensaje anterior.
pause
exit /b 1

:find_python
rem Busca un Python 3.10 o posterior: en el PATH, con el lanzador py o en la carpeta de instalacion por
rem usuario de python.org (%LOCALAPPDATA%\Programs\Python), aunque no este en el PATH. El alias de la
rem Microsoft Store no pasa la comprobacion de version, asi que no se usa.
set "BASE_PY="
set "BASE_ARGS="
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "BASE_PY=python"
    exit /b 0
)
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "BASE_PY=py"
    set "BASE_ARGS=-3"
    exit /b 0
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~fD\python.exe" (
        "%%~fD\python.exe" -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
        if not errorlevel 1 set "BASE_PY=%%~fD\python.exe"
    )
)
if defined BASE_PY exit /b 0
exit /b 1
