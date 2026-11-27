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

if (-not (Test-Venv)) {
    Write-Host ""
    Write-Host "  Virtual environment missing or broken. Running install.ps1..."
    & (Join-Path $ScriptDir "install.ps1")
    if (-not (Test-Venv)) {
        Write-Host "  [ERROR] The virtual environment still does not work. See the messages above." -ForegroundColor Red
        exit 1
    }
}
$VenvPython = Get-VenvPython

Write-Host ""
Write-Host "  TrackWasher - Starting Streamlit UI..."
Write-Host "  -----------------------------------------"
Write-Host ""

# "python -m streamlit" always runs with the venv interpreter.
& $VenvPython -m streamlit run (Join-Path $ScriptDir "trackwasher.py") --server.headless=false
