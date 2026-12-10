# Start the Spider Portal: builds the frontend if needed, then serves everything on http://127.0.0.1:8000
param([switch]$Rebuild, [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

if ($Rebuild -or -not (Test-Path "$root\frontend\dist\index.html")) {
    Push-Location "$root\frontend"
    if (-not (Test-Path node_modules)) { npm install --no-audit --no-fund }
    npm run build
    Pop-Location
}

Push-Location "$root\backend"
$env:SPIDER_PORT = "$Port"   # keeps the default OAuth redirect URI on the same port
Write-Host "Spider Portal -> http://127.0.0.1:$Port" -ForegroundColor Cyan
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port $Port
Pop-Location
