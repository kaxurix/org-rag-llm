param([ValidateRange(1, 65535)][int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$ragPython = Join-Path $PSScriptRoot 'venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $ragPython)) {
    $ragPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
}
if (-not (Test-Path -LiteralPath $ragPython)) {
    throw 'Buat virtual environment dan instal requirements.txt sesuai README.md terlebih dahulu.'
}
Write-Host "CampusOrg: http://127.0.0.1:$Port"
& $ragPython -B -m uvicorn main:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
