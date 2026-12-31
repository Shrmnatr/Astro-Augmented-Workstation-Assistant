# Build Augmented Workstation v2 standalone .exe + Windows installer
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "1/3 Stopping running AugmentedWorkstation instances & syntax check..."
Get-Process AugmentedWorkstation -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 400
& .\.venv\Scripts\python.exe -m py_compile workstation\main.py workstation\core\hotkeys.py workstation\ui\main_window.py astro_service\server.py

Write-Host "2/3 Building standalone app with PyInstaller (excluding heavy WebEngine)..."
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean Workstation_v2.spec

$iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) {
    $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
}
if (-not (Test-Path $iscc)) {
    throw "Inno Setup 6 (ISCC.exe) not found."
}

Write-Host "3/3 Building Windows installer (installers\AugmentedWorkstation_Setup_x64.exe)..."
& $iscc Workstation_v2_Installer.iss
Write-Host "Done! Installer ready at: $PSScriptRoot\installers\AugmentedWorkstation_Setup_x64.exe"
