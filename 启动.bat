@echo off
rem Aegis launcher: start the desktop shell, or activate its window if already running.
rem Double-click this file in the repository root. See README.md.
setlocal
cd /d "%~dp0"

set "EXE="
if exist "%~dp0Aegis.exe" set "EXE=%~dp0Aegis.exe"
if not defined EXE if exist "%~dp0shell\src-tauri\target\release\aegis-shell.exe" set "EXE=%~dp0shell\src-tauri\target\release\aegis-shell.exe"
if not defined EXE if exist "%~dp0dist\Aegis-0.1.0-portable\Aegis.exe" set "EXE=%~dp0dist\Aegis-0.1.0-portable\Aegis.exe"

rem Already running? Bring the existing window to front instead of opening a second one.
tasklist /FI "IMAGENAME eq aegis-shell.exe" 2>NUL | find /I "aegis-shell.exe" >NUL
if not errorlevel 1 goto activate
tasklist /FI "IMAGENAME eq Aegis.exe" 2>NUL | find /I "Aegis.exe" >NUL
if not errorlevel 1 goto activate
if not defined EXE goto python_fallback

start "" /D "%~dp0" "%EXE%"
exit /b 0

:activate
powershell -NoProfile -WindowStyle Hidden -Command "$p = Get-Process aegis-shell,Aegis -ErrorAction SilentlyContinue | Select-Object -First 1; if ($p) { $w = New-Object -ComObject WScript.Shell; $w.AppActivate($p.Id) | Out-Null }"
exit /b 0

:python_fallback
where pythonw.exe >NUL 2>NUL
if errorlevel 1 goto no_python
rem No built shell found: run the local backend with pythonw and open the console in the browser.
if not exist "%~dp0config.yaml" python aegis.py init >NUL 2>NUL
start "" /D "%~dp0" pythonw.exe "%~dp0aegis.py" serve --port 18765
ping -n 4 127.0.0.1 >NUL
start "" "http://127.0.0.1:18765/"
exit /b 0

:no_python
echo Aegis shell not found and pythonw.exe is not in PATH.
echo Build the shell first:  cd shell ^&^& npx tauri build --no-bundle
echo Or install Python + dependencies:  pip install -r requirements.txt
pause
exit /b 1
