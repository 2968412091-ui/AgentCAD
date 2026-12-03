$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path (Split-Path -Parent $ProjectRoot) ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Python venv not found at $VenvPython"
    exit 1
}

Write-Host "Starting AgentCAD Engineering Workbench on http://127.0.0.1:8505 ..."
& $VenvPython -m streamlit run (Join-Path $ProjectRoot "agentcad\frontend\app.py") --server.port 8505 --browser.gatherUsageStats false
