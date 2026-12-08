@echo off
chcp 65001 >nul
title Fabrication de JARVIS.exe
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3

echo [1/3] Installation des outils de fabrication (une seule fois)...
%PY% -m pip install -q --upgrade pyinstaller edge-tts sounddevice tinytuya || goto erreur

echo [2/3] Fabrication de JARVIS.exe (2 a 4 minutes, laisse tourner)...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name JARVIS --collect-all edge_tts --collect-all certifi --add-data "ui_web;ui_web" --hidden-import interface_web --collect-all tinytuya --collect-all sounddevice --collect-all _sounddevice_data interface_graphique.py || goto erreur

echo [3/3] Finalisation...
copy /y dist\JARVIS.exe "%~dp0JARVIS.exe" >nul
rmdir /s /q build dist 2>nul
del JARVIS.spec 2>nul
echo.
echo Termine : JARVIS.exe est dans ce dossier. Double-clique dessus.
pause
exit /b 0

:erreur
echo.
echo ERREUR : la fabrication a echoue. Copie le message ci-dessus et envoie-le moi.
pause
exit /b 1
