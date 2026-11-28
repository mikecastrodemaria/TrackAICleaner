# ----------------------------------------------
#  TrackWasher - Start (Windows PowerShell)
# ----------------------------------------------

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir = Join-Path $ScriptDir ".venv"

# Find the venv interpreter (handle both Scripts and bin layouts)
function Get-VenvPython {
    $p = Join-Path $VenvDir "Scripts\python.exe"
    if (-not (Test-Path $p)) { $p = Join-Path $VenvDir "bin\python.exe" }
    return $p
}

# The venv is usable only if its interpreter still runs and streamlit imports.
# The folder can outlive the Python it was built from, so its presence is not enough.
function Test-Venv {
    $p = Get-VenvPython
    if (-not (Test-Path $p)) { return $false }
    try {
        $ErrorActionPreference = "Continue"
        & $p -c "import streamlit" 2>&1 | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

# Banner (plain ASCII on purpose: Windows PowerShell 5.1 misreads UTF-8 scripts without a BOM)
$Version = "?"
$m = Select-String -Path (Join-Path $ScriptDir "trackwasher.py") -Pattern '^__version__ = "(.*)"' | Select-Object -First 1
if ($m) { $Version = $m.Matches[0].Groups[1].Value }

$Banner = @'
   _____               _  __        __        _
  |_   _| __ __ _  ___| | \ \      / /_ _ ___| |__   ___ _ __
    | || '__/ _` |/ __| |/ /\ \ /\ / / _` / __| '_ \ / _ \ '__|
    | || | | (_| | (__|   <  \ V  V / (_| \__ \ | | |  __/ |
    |_||_|  \__,_|\___|_|\_\  \_/\_/ \__,_|___/_| |_|\___|_|
'@ -split "`n"
$Colors = @("Magenta", "Magenta", "DarkMagenta", "Blue", "Cyan")
Write-Host ""
for ($i = 0; $i -lt $Banner.Count; $i++) { Write-Host $Banner[$i].TrimEnd() -ForegroundColor $Colors[$i] }
Write-Host ""
Write-Host "   .:|:.:|||:.:|:.  " -ForegroundColor Magenta -NoNewline
Write-Host "v$Version"
Write-Host "   Pre-mastering & audio enhancement for AI-generated music" -ForegroundColor DarkGray
Write-Host ""

function Write-Ok($text) {
    Write-Host "   [OK] " -ForegroundColor Green -NoNewline
    Write-Host $text
}

Write-Host "   Checking the Python environment..." -ForegroundColor DarkGray
if (-not (Test-Venv)) {
    Write-Host ""
    Write-Host "   [!]  Virtual environment missing or broken. Running install.ps1..." -ForegroundColor Yellow
    & (Join-Path $ScriptDir "install.ps1")
    if (-not (Test-Venv)) {
        Write-Host "  [ERROR] The virtual environment still does not work. See the messages above." -ForegroundColor Red
        exit 1
    }
}
$VenvPython = Get-VenvPython

$Versions = (& $VenvPython -c "import platform, streamlit; print(platform.python_version(), streamlit.__version__)") -split " "
Write-Ok "Python $($Versions[0])  (.venv)"
Write-Ok "Streamlit $($Versions[1])"
Write-Ok "TrackWasher $Version ready"
Write-Host ""
Write-Host "   Opening the app in your browser. Ctrl+C stops it." -ForegroundColor Cyan
Write-Host ""

# "python -m streamlit" always runs with the venv interpreter.
& $VenvPython -m streamlit run (Join-Path $ScriptDir "trackwasher.py") --server.headless=false
