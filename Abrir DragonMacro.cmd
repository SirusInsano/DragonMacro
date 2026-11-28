@echo off
setlocal
cd /d "%~dp0"

if exist "F:\Temp" (
    set "TEMP=F:\Temp"
    set "TMP=F:\Temp"
)

set "PY_EXE=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PY_EXE%" (
    set "PY_EXE=%~dp0.venv\Scripts\python.exe"
)

if not exist "%PY_EXE%" (
    echo [DragonMacro] Ambiente virtual .venv nao encontrado em %~dp0.venv
    pause
    exit /b 1
)

start "" "%PY_EXE%" "%~dp0run_dragonmacro.py" %*
endlocal
