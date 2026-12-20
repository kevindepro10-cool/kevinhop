param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:LOCALAPPDATA "kevinhop"

New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Recurse -Force (Join-Path $root "kevinhop") $dest
Copy-Item -Force (Join-Path $root "run.py") $dest

$launcher = Join-Path $dest "kevin-hop.cmd"
@"
@echo off
"$Python" "$dest\run.py" %*
"@ | Set-Content -Encoding ASCII $launcher

Write-Host "installed to $dest"
Write-Host "launcher: $launcher"
Write-Host "add to PATH, then: kevin-hop --doctor"
Write-Host "or double-click dist\kevin-hop.exe after running build.ps1"
