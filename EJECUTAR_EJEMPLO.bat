@echo off
setlocal
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
set PYTHONUTF8=1
if exist "%PY%" "%PY%" herramientas\entorno.py comprobar >nul 2>&1 && goto preparado
echo Preparando DermaDose antes de abrir el ejemplo...
set DERMADOSE_DESATENDIDO=1
call "%~dp0INSTALAR_DERMADOSE.bat" || exit /b 1
set "DERMADOSE_DESATENDIDO="
:preparado
set "CASE=%~dp0examples\ejemplo"
echo Escribe la ruta de la carpeta del caso: un RDSR .dcm y un perfil de equipo .json.
echo Pulsa Intro para usar "%CASE%" (copia antes tu RDSR en ella).
set /p "CASE=Carpeta: "
set "CASE=%CASE:"=%"
if not exist "%CASE%\." goto error
echo.
powershell.exe -NoProfile -Command "& $env:PY -m dermadose.caso $env:CASE --mesh auto --interactive --visor-interactivo; exit $LASTEXITCODE" || goto error
echo.
pause
exit /b 0

:error
echo.
echo No se pudo completar la ejecucion. Revisa el mensaje anterior.
pause
exit /b 1
