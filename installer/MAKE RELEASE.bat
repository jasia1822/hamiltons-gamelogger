@echo off
rem Downloads the apps Setup carries (only what is missing) and builds the three installers into installer\Output.
title Build Hamiltons GameLogger
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make-release.ps1" -Fetch
echo.
pause
