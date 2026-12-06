param(
    [switch]$Clean,
    [switch]$SkipTests
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$venv = Join-Path $root ".venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Creating virtual environment (.venv) ..."
    py -3.12 -m venv $venv
    if ($LASTEXITCODE -ne 0) {
        python -m venv $venv
    }
    if (-not (Test-Path $python)) {
        throw "failed to create a virtual environment"
    }
}

Write-Host "Installing build dependencies ..."
& $python -m pip install --upgrade pip --quiet
& $python -m pip install -r requirements-dev.txt --quiet
if ($LASTEXITCODE -ne 0) {
    throw "dependency installation failed"
}

if (-not $SkipTests) {
    Write-Host "Running tests ..."
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) {
        throw "tests failed"
    }
}

if ($Clean) {
    Remove-Item -Recurse -Force (Join-Path $root "build"), (Join-Path $root "dist") -ErrorAction SilentlyContinue
}

if (-not (Test-Path (Join-Path $root "assets\icon.ico"))) {
    Write-Host "Generating icon assets ..."
    & $python (Join-Path $root "scripts\make_icon.py")
    if ($LASTEXITCODE -ne 0) {
        throw "icon generation failed"
    }
}

Write-Host "Building single-file executable ..."
$exePath = Join-Path $root "dist\KyoproEditor.exe"
if (Test-Path $exePath) {
    try {
        $stream = [System.IO.File]::Open($exePath, 'Open', 'ReadWrite', 'None')
        $stream.Close()
    }
    catch {
        throw "dist\KyoproEditor.exe is in use. Close the running app and try again."
    }
}
& $python -m PyInstaller --noconfirm --clean packaging/kyopro_editor.spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed"
}

Write-Host ""
Write-Host "Done: $root\dist\KyoproEditor.exe"
