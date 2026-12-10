# Gwangpo Voice server (Windows PowerShell). Activate the engine's venv first, then: .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force data | Out-Null
$tf = Join-Path $PSScriptRoot "data/.token"
if (-not $env:GWANGPO_TOKEN) {
  if (-not (Test-Path $tf)) { python -c "import secrets; print(secrets.token_urlsafe(24))" | Out-File -Encoding ascii $tf }
  $env:GWANGPO_TOKEN = (Get-Content $tf -Raw).Trim()
}
if (-not $env:GWANGPO_DATA) { $env:GWANGPO_DATA = Join-Path $PSScriptRoot "data" }
if (-not $env:GWANGPO_STUDIO) { $env:GWANGPO_STUDIO = Join-Path $PSScriptRoot "studio" }
$h = if ($env:GWANGPO_HOST) { $env:GWANGPO_HOST } else { "127.0.0.1" }
$p = if ($env:GWANGPO_PORT) { $env:GWANGPO_PORT } else { "7788" }
Write-Host "Gwangpo Voice: http://${h}:${p}   (login token: data/.token)"
Set-Location server
python -m uvicorn app:app --host $h --port $p --workers 1
