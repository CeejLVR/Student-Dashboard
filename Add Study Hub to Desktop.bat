@echo off
rem Puts a "Study Hub" shortcut on your desktop that starts the app.
cd /d "%~dp0"
set "HUB=%~dp0"
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Study Hub.lnk'); $s.TargetPath = $env:HUB + 'Start Study Hub.bat'; $s.WorkingDirectory = $env:HUB; $s.WindowStyle = 7; $s.Save()"
if errorlevel 1 (echo The shortcut could not be made.) else (echo Done: "Study Hub" is on your desktop.)
pause
