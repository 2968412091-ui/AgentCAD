$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

$CandidatePythons = @(
    (Join-Path $ProjectRoot ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path -Parent $ProjectRoot) ".venv\Scripts\python.exe")
)

$PythonExe = $null
foreach ($cand in $CandidatePythons) {
    if (Test-Path $cand) {
        $PythonExe = $cand
        break
    }
}
if (-not $PythonExe) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $PythonExe = $cmd.Source }
}
if (-not $PythonExe) {
    Write-Error "Python executable not found. Activate a Python >=3.12 environment first."
    exit 1
}

Write-Host "Starting AgentCAD Engineering Workbench on http://127.0.0.1:8505 ..."
& $PythonExe -m streamlit run (Join-Path $ProjectRoot "agentcad\frontend\app.py") --server.port 8505 --browser.gatherUsageStats false
