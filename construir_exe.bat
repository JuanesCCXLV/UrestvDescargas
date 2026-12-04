@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ====================================================
echo   Generando "Urestv Descargas.exe"
echo ====================================================

rem --- buscar Python (primero el lanzador "py", luego "python") ---
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [ERROR] No encontre Python. Instalalo desde https://www.python.org/downloads/
    echo         y marca la casilla "Add python.exe to PATH" durante la instalacion.
    pause
    exit /b 1
)

%PY% -m venv .venv_build
if errorlevel 1 ( echo [ERROR] No pude crear el entorno. & pause & exit /b 1 )
call .venv_build\Scripts\activate.bat

python -m pip install --upgrade pip pyinstaller openpyxl
if errorlevel 1 ( echo [ERROR] No pude instalar PyInstaller u openpyxl. Revisa internet. & pause & exit /b 1 )

pyinstaller --noconfirm --clean --onefile --windowed --name "Urestv Descargas" urestv_descargas.py
if errorlevel 1 ( echo [ERROR] Fallo la compilacion. & pause & exit /b 1 )

echo.
echo ====================================================
echo   LISTO:  dist\Urestv Descargas.exe
echo   Copia ese .exe a donde quieras (no necesita instalacion).
echo ====================================================
pause
