<#
.SYNOPSIS
Build the Encore Studio Windows onedir zip. Prepared Dec 17, 2026.

.DESCRIPTION
NOT YET RUN ANYWHERE. PyInstaller was absent from the machine this was
prepared on and nothing was downloaded or installed to test it, so
treat the first run as a test of this script as much as of the app.
Read docs/PACKAGING.md and docs/RELEASE-CHECKLIST.md first.

This script downloads nothing and installs nothing. Python, PySide6
and PyInstaller must already be present in the interpreter you point
it at, at the versions pinned for the build (packaging/build-pins.txt,
see build-pins.example.txt). If anything is missing or a different
version, it stops and says so instead of fixing it for you.

Two modes:
  -Mode Test     desk build for checking the frozen app. Unresolved
                 release gates are printed, not enforced. The zip is
                 named with -test and must never be published.
  -Mode Release  refuses unless every gate this script can check is
                 closed: pins file present and matching, version info
                 generated, icon present, licence texts present.
                 Gates a script cannot check (artwork licence boundary,
                 FFmpeg supply, hardware flights, the owner's go) stay
                 on docs/RELEASE-CHECKLIST.md and are not waived here.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1 `
      -Python "py -3.12" -Version 0.1.0 -Mode Test
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [ValidateSet("Test", "Release")][string]$Mode = "Test",
    [string]$Python = "py -3.12"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = $Python -split " "

function Invoke-Py {
    param([string[]]$PyArgs)
    $Lead = @()
    if ($Py.Length -gt 1) { $Lead = $Py[1..($Py.Length - 1)] }
    & $Py[0] @($Lead + $PyArgs)
    if ($LASTEXITCODE -ne 0) { throw "python failed: $($PyArgs -join ' ')" }
}

Write-Host "Encore Studio $Version, mode $Mode"
Write-Host "Gates this script cannot check stay on docs/RELEASE-CHECKLIST.md:"
Write-Host "  FFmpeg supply, looping encoder,"
Write-Host "  hardware flights, real card test, the owner's go."

# The build version and the app version are one string: refuse to
# build a version the app does not claim in __init__.py. The release
# workflow checks the same thing before it gets here.
$InitPy = Join-Path $Root "src\encore_studio\__init__.py"
$AppVersion = $null
foreach ($Line in Get-Content $InitPy) {
    if ($Line -match '^\s*__version__\s*=\s*"([^"]+)"') { $AppVersion = $Matches[1]; break }
}
if ($AppVersion -ne $Version) {
    throw "version mismatch: -Version $Version but __version__ in src\encore_studio\__init__.py is '$AppVersion'. Bump __version__ to the version being built, or pass the matching -Version."
}

# 1. Interpreter and tools, present already or stop. No pip, ever.
Invoke-Py @("-c", "import sys; print('Python', sys.version)")
Invoke-Py @("-c", "import PySide6; print('PySide6', PySide6.__version__)")
Invoke-Py @("-c", "import PyInstaller; print('PyInstaller', PyInstaller.__version__)")

# 2. Pins. Required for Release, printed about for Test.
$Pins = Join-Path $PSScriptRoot "build-pins.txt"
if (-not (Test-Path $Pins)) {
    if ($Mode -eq "Release") {
        throw "packaging/build-pins.txt missing. Copy build-pins.example.txt, fill every pin from the real build environment, and check the printed versions above match it."
    }
    Write-Host "WARNING: no build-pins.txt. Test build only."
} else {
    Write-Host "Pins file (check it against the versions printed above):"
    Get-Content $Pins | Write-Host
}

# 3. Core tests, synthetic only. A red suite builds nothing.
$env:PYTHONPATH = "src;tests"
Invoke-Py @("-m", "unittest", "discover", "-s", "tests")

# 4. Version info for the exact version.
Invoke-Py @("packaging/make_version_info.py", "--version", $Version)

if ($Mode -eq "Release" -and -not (Test-Path (Join-Path $PSScriptRoot "encore-studio.ico"))) {
    throw "packaging/encore-studio.ico missing. A release needs a real icon, and the artwork licence gate closed first."
}

# 5. Onedir build. --clean so no stale module rides along.
Invoke-Py @("-m", "PyInstaller", "--clean", "--noconfirm",
            "packaging/EncoreStudio.spec")

$Dist = Join-Path $Root "dist\EncoreStudio"
if (-not (Test-Path (Join-Path $Dist "EncoreStudio.exe"))) {
    throw "build finished but dist\EncoreStudio\EncoreStudio.exe is missing"
}

# 6. Licence and reading matter beside the executable, where a player
#    can find it without digging through the runtime folder.
Copy-Item "LICENSE" $Dist
Copy-Item "docs\NOTICES.md" $Dist
Copy-Item "docs\USER-GUIDE.md" $Dist
$Licences = Join-Path $Dist "licences"
New-Item -ItemType Directory -Force $Licences | Out-Null
Copy-Item "src\encore_studio\assets\fonts\Inter-OFL.txt" $Licences
Copy-Item "src\encore_studio\assets\fonts\SedgwickAveDisplay-OFL.txt" $Licences
# Python, PySide6, Qt and PyInstaller bootloader texts, read from the
# interpreter that just built the folder (packaging/collect_licences.py).
# It stops the build if any text is missing.
Invoke-Py @("packaging/collect_licences.py", $Licences)

# 7. Inventory of what actually got zipped, kept beside the zip.
$Inventory = Join-Path $Root "dist\EncoreStudio-$Version-inventory.txt"
Get-ChildItem $Dist -Recurse -File | ForEach-Object {
    "{0}  {1}  {2}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash,
        $_.Length, $_.FullName.Substring($Dist.Length + 1)
} | Set-Content $Inventory
Write-Host "Inventory: $Inventory"

# 8. Zip the one folder, then hash the final zip. The hash is published
#    beside the release, never only inside the zip.
$Suffix = if ($Mode -eq "Test") { "-test" } else { "" }
$Zip = Join-Path $Root "dist\EncoreStudio-$Version-windows$Suffix.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
Compress-Archive -Path $Dist -DestinationPath $Zip
$Hash = (Get-FileHash $Zip -Algorithm SHA256).Hash
Write-Host ""
Write-Host "Zip:     $Zip"
Write-Host "SHA-256: $Hash"
Write-Host ""
Write-Host "Not done by this script: extracting the zip fresh and running"
Write-Host "it, checking fonts and artwork load in the frozen app, the"
Write-Host "licence inventory read-through, or any publishing step."
