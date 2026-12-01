$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv/Scripts/python.exe)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.14 x64 is required.' }
}
& .venv/Scripts/python.exe -m pip install --require-hashes --only-binary=:all: -r requirements-hashed.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
$goPin = Get-Content upstream/go-toolchain.json -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force vendor/bin,toolchains | Out-Null
$archivePath = Join-Path $PSScriptRoot 'toolchains/go.zip'
if (-not (Test-Path -LiteralPath $archivePath)) {
    Invoke-WebRequest ('https://go.dev/dl/' + $goPin.filename) -OutFile $archivePath
}
if ((Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $goPin.sha256) { throw 'Go archive SHA-256 mismatch.' }
if (-not (Test-Path toolchains/go/bin/go.exe)) { Expand-Archive -LiteralPath $archivePath -DestinationPath toolchains }
$env:GOCACHE = Join-Path $PSScriptRoot 'toolchains/gocache'
$env:GOMODCACHE = Join-Path $PSScriptRoot 'toolchains/gomodcache'
$env:GOTOOLCHAIN = 'local'
$env:GOPROXY = 'https://proxy.golang.org'
$env:GOSUMDB = 'sum.golang.org'
& toolchains/go/bin/go.exe -C backend/ipatool mod download
if ($LASTEXITCODE -ne 0) { throw 'Go module download/checksum verification failed.' }
& .venv/Scripts/python.exe tools/build_engine.py
if ($LASTEXITCODE -ne 0) { throw 'Source build verification failed.' }
Write-Host 'Ready. Run start.cmd or build.ps1.'
