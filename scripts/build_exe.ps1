# ============================================================================
# adn-replication - Build de ADNReplication.exe con PyInstaller (Windows)
# Uso:
#   powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
# ============================================================================

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[1/4] Creando entorno virtual .venv..." -ForegroundColor Cyan
    python -m venv .venv
}

$Py = ".venv\Scripts\python.exe"
Write-Host "[2/4] Instalando dependencias..." -ForegroundColor Cyan
& $Py -m pip install --upgrade pip
& $Py -m pip install -r requirements.txt

Write-Host "[3/4] Compilando ADNReplication.exe..." -ForegroundColor Cyan
$IconArg = @()
if (Test-Path "assets\adn_sync.ico") {
    $IconArg = @("--icon", "assets\adn_sync.ico", "--add-data", "assets;assets")
}

& $Py -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "ADNReplication" `
    @IconArg `
    --collect-all customtkinter `
    --hidden-import win32timezone `
    --hidden-import servicemanager `
    --hidden-import win32serviceutil `
    --hidden-import win32service `
    --hidden-import win32event `
    --hidden-import pymysql `
    adn_sync.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller falló con código de salida $LASTEXITCODE. Si ADNReplicationService está corriendo, detén el servicio primero."
}

Write-Host "[4/4] Build completado." -ForegroundColor Green
Write-Host "Ejecutable generado en: $Root\dist\ADNReplication.exe"
Write-Host "Copie .env.example como .env junto al .exe antes de iniciar."
