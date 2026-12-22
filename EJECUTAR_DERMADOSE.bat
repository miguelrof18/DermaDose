@echo off
setlocal
rem Abre la aplicacion DermaDose. Si el entorno falta, esta roto o hay dependencias nuevas,
rem lo prepara antes con INSTALAR_DERMADOSE.bat.
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
set PYTHONUTF8=1
if not exist "%PY%" goto instalar
"%PY%" herramientas\entorno.py comprobar >nul 2>&1 || goto instalar
goto abrir

:instalar
if exist "%PY%" "%PY%" herramientas\entorno.py comprobar
echo Preparando DermaDose antes de abrirlo...
set DERMADOSE_DESATENDIDO=1
call "%~dp0INSTALAR_DERMADOSE.bat" || exit /b 1
set "DERMADOSE_DESATENDIDO="

:abrir
"%PY%" -m dermadose.app %* || goto error
exit /b 0

:error
echo No se pudo abrir DermaDose. Revise el mensaje anterior.
pause
exit /b 1
