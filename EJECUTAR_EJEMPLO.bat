@echo off
setlocal
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto venv_ready
call :find_python || goto python_missing
"%BASE_PY%" %BASE_ARGS% -m venv .venv || goto error
:venv_ready
"%PY%" -m pip show dermadose >nul 2>&1
if errorlevel 1 (
    "%PY%" -m pip install -e . || goto error
)
set "CASE=%~dp0examples\ejemplo"
echo Introduce otra ruta o pulsa Intro para usar el ejemplo incluido.
echo Pulsa Intro para usar: "%CASE%"
set /p "CASE=Carpeta: "
set "CASE=%CASE:"=%"
if not exist "%CASE%\." goto error
echo.
powershell.exe -NoProfile -Command "& $env:PY -m dermadose.caso $env:CASE --mesh auto --interactive --visor-interactivo; exit $LASTEXITCODE" || goto error
echo.
pause
exit /b 0

:python_missing
echo No se encuentra Python 3.10 o posterior. Instalelo desde https://www.python.org/downloads/windows/
echo y marque "Add python.exe to PATH".
pause
exit /b 1

:error
echo.
echo No se pudo completar la ejecucion. Revisa el mensaje anterior.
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
