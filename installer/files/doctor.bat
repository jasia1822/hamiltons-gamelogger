@echo off
rem GameLogger self-test: checks HWiNFO and its hotkey, PresentMon, the scheduled tasks and game detection.
rem Easier: open GameLogger from the desktop icon and press "Check setup".
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0"
"python\python.exe" -m gamelogger doctor
echo.
echo Report saved to data\logs\doctor.txt
pause
