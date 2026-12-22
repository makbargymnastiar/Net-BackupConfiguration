# Build node_manager/static/css/app.css with the Tailwind standalone CLI.
# Run after changing any Tailwind class in templates/ or static/js/.
#   .\scripts\build-css.ps1          one-off minified build
#   .\scripts\build-css.ps1 -Watch   rebuild on every save
param([switch]$Watch)
$ErrorActionPreference = "Stop"
$Version = "v4.1.11"
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root ".tools"
$Bin = Join-Path $Tools "$Version-tailwindcss-windows-x64.exe"
if (-not (Test-Path $Bin)) {
  New-Item -ItemType Directory -Force $Tools | Out-Null
  Write-Host "Downloading Tailwind CLI $Version..."
  Invoke-WebRequest -Uri "https://github.com/tailwindlabs/tailwindcss/releases/download/$Version/tailwindcss-windows-x64.exe" -OutFile $Bin
}
Push-Location (Join-Path $Root "node_manager")
try {
  if ($Watch) { & $Bin -i static/src/app.css -o static/css/app.css --watch }
  else { & $Bin -i static/src/app.css -o static/css/app.css --minify }
} finally { Pop-Location }
