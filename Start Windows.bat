@echo off
setlocal
cd /d "%~dp0"

where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw "%~dp0launcher.pyw"
    exit /b 0
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0launcher.pyw"
    exit /b 0
)

where py >nul 2>&1
if %errorlevel%==0 (
    start "" py "%~dp0launcher.pyw"
    exit /b 0
)

where python >nul 2>&1
if %errorlevel%==0 (
    start "" python "%~dp0launcher.pyw"
    exit /b 0
)

echo Python 3 nao encontrado. Instale o Python 3 em https://www.python.org/downloads/
echo (Marque a opcao "Add Python to PATH" durante a instalacao.)
pause
exit /b 1
