param(
    [string]$Python = "python",
    [string]$Repo = "kevindepro10-cool/kevin-hop",
    [switch]$SkipBuild,
    [switch]$Draft
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$version = ((& $Python -c "import sys; sys.path.insert(0, r'$root'); from kevinhop import __version__; print(__version__)") | Select-Object -Last 1).Trim()
if (-not $version) { throw "could not read kevinhop version" }

if (-not $SkipBuild) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "build.ps1")
    if (-not (Test-Path (Join-Path $root "dist\kevin-hop.exe"))) { throw "app build failed" }
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "build_installer.ps1") -Python $Python
}

$installer = Join-Path $root "dist\kevin-hop-setup-$version.exe"
if (-not (Test-Path $installer)) { throw "installer not found: $installer" }

$tag = "v$version"
$notes = @"
kevin hop $version

Installer for kevin hop $version. Only the installer is attached as a release asset. Source code, installer source, build scripts and the website are public in the repository - no settings, logs, reports or other personal files are included.
"@
$notesFile = Join-Path $env:TEMP "kevin-hop-release-notes-$version.txt"
Set-Content -Path $notesFile -Value $notes -Encoding UTF8

$releaseArgs = @("release", "create", $tag, $installer, "--repo", $Repo, "--title", "kevin hop $version", "--notes-file", $notesFile)
if ($Draft) { $releaseArgs += "--draft" }
& gh @releaseArgs
if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }
Write-Host "released $tag with $installer"
