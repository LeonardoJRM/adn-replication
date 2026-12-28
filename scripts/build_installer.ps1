# ============================================================================
# adn-replication - Compila el instalador Windows con Inno Setup 6
# Uso:
#   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
#   (Agrega -BuildExe si también deseas recompilar dist\ADNReplication.exe)
# ============================================================================

param(
    [switch]$BuildExe
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if ($BuildExe -or -not (Test-Path "dist\ADNReplication.exe")) {
    Write-Host "[1/2] Compilando ADNReplication.exe..." -ForegroundColor Cyan
    & "$PSScriptRoot\build_exe.ps1"
}

$Candidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
)
$Iscc = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) { $Iscc = $cmd.Source }
}
if (-not $Iscc) {
    throw "No se encontró Inno Setup 6 (ISCC.exe). Instálalo con: winget install JRSoftware.InnoSetup"
}

Write-Host "[2/2] Generando instalador con Inno Setup ($Iscc)..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "dist\installer" | Out-Null
& $Iscc "installer\ADNReplicationSetup.iss"
if ($LASTEXITCODE -ne 0) {
    throw "ISCC.exe falló con código $LASTEXITCODE"
}

$Setup = Get-ChildItem "dist\installer\ADNReplicationSetup-*.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
Write-Host ""
Write-Host "[OK] Instalador generado:" -ForegroundColor Green
Write-Host ("     {0} ({1:N2} MB)" -f $Setup.FullName, ($Setup.Length / 1MB))
