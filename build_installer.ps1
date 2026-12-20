param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$version = ((& $Python -c "import sys; sys.path.insert(0, r'$root'); from kevinhop import __version__; print(__version__)") | Select-Object -Last 1).Trim()
if (-not $version) { throw "could not read kevinhop version" }

$payload = Join-Path $root "dist\kevin-hop.exe"
if (-not (Test-Path $payload)) { throw "dist\kevin-hop.exe not found - run build.ps1 first" }

$name = "kevin-hop-setup-$version"
$work = Join-Path $root "build\installer"
$dist = Join-Path $root "dist"

& $Python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name $name `
    --distpath $dist `
    --workpath $work `
    --specpath $work `
    --paths $root `
    --add-data "$payload;payload" `
    --hidden-import tkinter `
    --hidden-import tkinter.ttk `
    --hidden-import tkinter.filedialog `
    --hidden-import tkinter.messagebox `
    (Join-Path $root "installer\installer.py")
if ($LASTEXITCODE -ne 0) { throw "installer build failed" }

$out = Join-Path $dist "$name.exe"
Write-Host "built: $out"
Get-FileHash $out -Algorithm SHA256 | Format-List
