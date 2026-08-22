# Lanzador de AI Screen Quiz Helper.
#
#   .\run.ps1              inicia la aplicación
#   .\run.ps1 -Setup       crea el entorno virtual e instala las dependencias
#   .\run.ps1 -Console     muestra la consola (útil para depurar)
[CmdletBinding()]
param(
    [switch]$Setup,
    [switch]$Console
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$venv = Join-Path $PSScriptRoot ".venv"
$python = Join-Path $venv "Scripts\python.exe"
$pythonw = Join-Path $venv "Scripts\pythonw.exe"

# --- Entorno virtual --------------------------------------------------------
if ($Setup -or -not (Test-Path $python)) {
    $system = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $system) {
        Write-Error "No se encontró Python. Instálalo desde https://www.python.org/downloads/windows/"
    }
    Write-Host "Creando el entorno virtual..." -ForegroundColor Cyan
    & $system -m venv $venv
    & $python -m pip install --upgrade pip
    & $python -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")
    Write-Host "Entorno listo." -ForegroundColor Green
    if ($Setup) { return }
}

# --- Tesseract --------------------------------------------------------------
if (-not $env:TESSERACT_CMD) {
    $candidates = @(
        "$env:ProgramFiles\Tesseract-OCR\tesseract.exe",
        "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe",
        "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe",
        "$env:USERPROFILE\scoop\apps\tesseract\current\tesseract.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $env:TESSERACT_CMD = $c; break }
    }
}
if (-not $env:TESSERACT_CMD) {
    Write-Warning "No se encontró Tesseract OCR. Instálalo o indica la ruta en Ajustes."
}

# --- Ollama -----------------------------------------------------------------
if (-not (Get-Process -Name "ollama" -ErrorAction SilentlyContinue)) {
    $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $ollama) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
    if (Test-Path $ollama) {
        Write-Host "Arrancando el servidor de Ollama..." -ForegroundColor Cyan
        Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden
    } else {
        Write-Warning "No se encontró Ollama. Descárgalo en https://ollama.com/download"
    }
}

# --- Aplicación -------------------------------------------------------------
if ($Console) {
    & $python (Join-Path $PSScriptRoot "main.py") @args
} else {
    Start-Process -FilePath $pythonw -ArgumentList (Join-Path $PSScriptRoot "main.py")
}
