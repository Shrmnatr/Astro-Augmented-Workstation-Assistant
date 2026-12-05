# Build standalone Astro.exe + Astro_Setup_x64.exe installer
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "1/3 Stopping running Astro instances & syntax check..."
Get-Process Astro -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 400
& .\.venv\Scripts\python.exe -m py_compile app_paths.py astro_assistant.py astro_bot_widget.py hand_mouse_engine.py voice_command_engine.py kinect_studio_gui.py

Write-Host "2/3 Building standalone app with PyInstaller..."
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean Astro.spec

$iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) {
    $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
}
if (-not (Test-Path $iscc)) {
    throw "Inno Setup 6 (ISCC.exe) not found."
}

Write-Host "3/3 Building Windows installer (installers\Astro_Setup_x64.exe)..."
& $iscc Astro_Installer.iss
Write-Host "Done! Installer ready at: $PSScriptRoot\installers\Astro_Setup_x64.exe"
