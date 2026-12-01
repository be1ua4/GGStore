$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$builderPython = '.build-venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $builderPython)) { $builderPython = '.venv/Scripts/python.exe' }
& $builderPython tools/build_engine.py
if ($LASTEXITCODE -ne 0) { throw 'Engine build failed.' }
& $builderPython tools/build.py --name GGStore
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
Write-Host 'Ready: dist/GGStore/GGStore.exe'
