# Build standalone Windows EXE for Steam Turbo (Steam 极速下载助手)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$iconArg = @()
$iconPath = Join-Path $PSScriptRoot "assets\icon.ico"
if (Test-Path $iconPath) {
    $iconArg = @("--icon", $iconPath)
}

python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "Steam极速下载助手" `
    @iconArg `
    --add-data "web;web" `
    --add-data "assets;assets" `
    --collect-all webview `
    --collect-all clr_loader `
    --collect-all pythonnet `
    --hidden-import "webview.platforms.edgechromium" `
    --hidden-import "webview.platforms.winforms" `
    --exclude-module pytest `
    --exclude-module tkinter `
    run.py

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "Build succeeded: $(Join-Path $PSScriptRoot 'dist\Steam极速下载助手.exe')"
