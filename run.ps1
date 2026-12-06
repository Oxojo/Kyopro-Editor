# Creates a virtual environment if needed, installs dependencies, and starts
# the editor. Usage:  .\run.ps1  [file.cpp]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$EditorArgs
)

$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

$venv = Join-Path $PSScriptRoot ".venv"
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
    & $python -m pip install --upgrade pip --quiet
    & $python -m pip install -r requirements.txt --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "dependency installation failed"
    }
}

& $python main.py @EditorArgs
