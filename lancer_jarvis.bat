@echo off
chcp 65001 >nul
cd /d "%~dp0"
where pyw >nul 2>nul
if not errorlevel 1 (
  pyw -3 "%~dp0interface_graphique.py" %*
  exit /b
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  pythonw "%~dp0interface_graphique.py" %*
  exit /b
)
python "%~dp0interface_graphique.py" %*
if errorlevel 1 pause
