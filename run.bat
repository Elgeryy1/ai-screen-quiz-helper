@echo off
REM Lanzador de AI Screen Quiz Helper
REM - Fija la ruta de Tesseract (instalado con Scoop)
REM - Arranca el servidor de Ollama si no esta en marcha
REM - Abre la aplicacion con el entorno virtual del proyecto
cd /d "%~dp0"

if not defined TESSERACT_CMD set "TESSERACT_CMD=%USERPROFILE%\scoop\apps\tesseract\current\tesseract.exe"

tasklist /fi "imagename eq ollama.exe" | find /i "ollama.exe" >nul
if errorlevel 1 start "" /min "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve

start "" ".venv\Scripts\pythonw.exe" main.py
