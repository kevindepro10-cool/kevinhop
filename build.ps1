param(
    [string]$Name = "kevin-hop",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

& $Python -m pip install --quiet --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) { throw "pyinstaller install failed" }

$WebviewDir = ((& $Python -c "import webview, os; print(os.path.dirname(webview.__file__))") | Select-Object -Last 1).Trim()
$PythonnetDir = ((& $Python -c "import pythonnet, os; print(os.path.dirname(pythonnet.__file__))") | Select-Object -Last 1).Trim()
$ClrLoaderDir = ((& $Python -c "import clr_loader, os; print(os.path.dirname(clr_loader.__file__))") | Select-Object -Last 1).Trim()
$Arch = ((& $Python -c "import platform; print(platform.machine().lower())") | Select-Object -Last 1).Trim()
$LoaderArch = if ($Arch -in @("arm64", "aarch64")) { "win-arm64" } else { "win-x64" }

$WvHooks = Join-Path $WebviewDir "__pyinstaller"
$PnHooks = Join-Path $PythonnetDir "_pyinstaller"

$ArgsList = @(
    "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", $Name,
    "--distpath", (Join-Path $root "dist"),
    "--workpath", (Join-Path $root "build"),
    "--specpath", (Join-Path $root "build"),
    "--paths", $root,
    "--collect-all", "webview",
    "--collect-all", "pythonnet",
    "--collect-all", "clr_loader",
    "--add-data", ((Join-Path $root "kevinhop\ui") + ":kevinhop\ui"),
    "--add-data", ((Join-Path $root "_rtcfg\pythonnet.runtimeconfig.json") + ":_rtcfg"),
    "--add-data", ((Join-Path $WebviewDir "lib") + ":webview\lib"),
    "--add-data", ((Join-Path $WebviewDir "js") + ":webview\js"),
    "--add-data", ((Join-Path $WebviewDir "lib\Microsoft.Web.WebView2.Core.dll") + ":."),
    "--add-data", ((Join-Path $WebviewDir "lib\Microsoft.Web.WebView2.WinForms.dll") + ":."),
    "--add-data", ((Join-Path $WebviewDir "lib\runtimes\$LoaderArch\native\WebView2Loader.dll") + ":."),
    "--hidden-import", "webview",
    "--hidden-import", "webview.platforms.winforms",
    "--hidden-import", "webview.platforms.edgechromium",
    "--hidden-import", "clr",
    "--hidden-import", "pythonnet",
    "--hidden-import", "clr_loader",
    "--hidden-import", "cffi",
    "--hidden-import", "_cffi_backend",
    "--hidden-import", "psutil",
    "--exclude-module", "webview.platforms.qt",
    "--exclude-module", "webview.platforms.gtk",
    "--exclude-module", "webview.platforms.android",
    "--exclude-module", "webview.platforms.cocoa",
    "--exclude-module", "webview.platforms.cef"
)
if (Test-Path $WvHooks) { $ArgsList += @("--additional-hooks-dir", $WvHooks) }
if (Test-Path $PnHooks) { $ArgsList += @("--additional-hooks-dir", $PnHooks) }
$ArgsList += (Join-Path $root "run.py")

$env:PYTHONNET_RUNTIME = "coreclr"
$env:PYTHONNET_CORECLR_RUNTIME_CONFIG = Join-Path $root "_rtcfg\pythonnet.runtimeconfig.json"

& $Python -m PyInstaller @ArgsList
if ($LASTEXITCODE -ne 0) { throw "build failed" }

Write-Host "built: $root\dist\$Name.exe"
Get-FileHash ".\dist\$Name.exe" -Algorithm SHA256 | Format-List
