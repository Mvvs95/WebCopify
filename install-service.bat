@echo off
setlocal
cd /d "%~dp0"
python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

set "TASK=CloneStudio"
schtasks /Delete /TN "%TASK%" /F >nul 2>&1
for /f "delims=" %%P in ('where pythonw') do set "PYW=%%P"
if not defined PYW (
  echo pythonw.exe not found.
  exit /b 1
)
schtasks /Create /TN "%TASK%" /TR "\"%PYW%\" \"%~dp0app.py\"" /SC ONLOGON /RL HIGHEST /F
if errorlevel 1 exit /b 1
echo.
echo Installed: %TASK% starts automatically at logon.
echo Open http://127.0.0.1:5000 or run: netstat -ano ^| findstr :5000
echo To stop: schtasks /End /TN "%TASK%"
echo To remove: schtasks /Delete /TN "%TASK%" /F
pause
