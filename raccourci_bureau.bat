@echo off
chcp 65001 >nul
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\JARVIS.lnk');$s.TargetPath='%~dp0lancer_jarvis.bat';$s.WorkingDirectory='%~dp0';$s.Save()"
echo Raccourci JARVIS cree sur le Bureau.
pause
