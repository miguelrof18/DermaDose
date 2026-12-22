@echo off
setlocal
rem Prepara DermaDose en esta carpeta: busca Python 3.10 o posterior (y lo instala si falta),
rem crea el entorno .venv, instala las dependencias y ofrece un acceso directo en el escritorio.
cd /d "%~dp0" || goto error
title Instalar DermaDose
echo.
echo  Instalacion de DermaDose
echo  ========================
echo.
call :buscar_python
if not defined BASE (
    echo No se ha encontrado Python 3.10 o posterior en este equipo.
    where winget >nul 2>&1 || goto python_manual
    choice /C SN /M "Instalar Python 3.12 para este usuario con winget"
    if errorlevel 2 goto python_manual
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    call :buscar_python
)
if not defined BASE goto python_manual
echo Python: %BASE%
echo.
set PYTHONUTF8=1
"%BASE%" herramientas\entorno.py instalar %* || goto error
if /i "%DERMADOSE_DESATENDIDO%"=="1" exit /b 0
echo.
choice /C SN /M "Crear un acceso directo a DermaDose en el escritorio"
if not errorlevel 2 "%BASE%" herramientas\entorno.py acceso-directo
echo.
echo Listo. Abra DermaDose con EJECUTAR_DERMADOSE.bat o con el acceso directo.
pause
exit /b 0

:buscar_python
set "BASE="
rem Primero el lanzador py (versiones recientes), despues python del PATH y las rutas de instalacion por usuario.
for %%V in (3.13 3.12 3.11 3.10 3.14 3) do (
    if not defined BASE for /f "delims=" %%P in ('py -%%V -c "import sys; sys.version_info >= (3, 10) and print(sys.executable)" 2^>nul') do set "BASE=%%P"
)
if not defined BASE for /f "delims=" %%P in ('python -c "import sys; sys.version_info >= (3, 10) and print(sys.executable)" 2^>nul') do set "BASE=%%P"
for %%V in (313 312 311 310 314) do (
    if not defined BASE if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "BASE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
)
exit /b 0

:python_manual
echo.
echo Instale Python 3.10 o posterior desde https://www.python.org/downloads/
echo (marque "Add python.exe to PATH") y vuelva a abrir INSTALAR_DERMADOSE.bat.
pause
exit /b 1

:error
echo.
echo No se pudo completar la instalacion. Revise el mensaje anterior.
pause
exit /b 1
