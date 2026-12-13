@echo off
setlocal
cd /d "%~dp0" || goto error
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
    if errorlevel 1 (
        py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
        if errorlevel 1 goto python_missing
        py -3 -m venv .venv || goto error
    ) else (
        python -m venv .venv || goto error
    )
)
set PYTHONUTF8=1
"%PY%" actualizar_dermadose.py || goto error
"%PY%" -m pip show dermadose >nul 2>&1
if errorlevel 1 "%PY%" -m pip install -e . || goto install_error
"%PY%" -m dermadose.app --puerto 0 || goto error
exit /b 0

:python_missing
echo Instale Python 3.10 o posterior desde python.org y marque "Add python.exe to PATH".
pause
exit /b 1

:install_error
echo No se pudo instalar DermaDose. Compruebe la conexion y el mensaje anterior.
pause
exit /b 1

:error
echo No se pudo abrir DermaDose. Revise el mensaje anterior.
pause
exit /b 1
