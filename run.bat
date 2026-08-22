@echo off
REM Lanzador de AI Screen Quiz Helper (delega en run.ps1).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
