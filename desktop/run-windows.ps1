$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$venvPython = Join-Path $repoRoot '.venv-windows\Scripts\python.exe'
$launcher = Get-Command py.exe -ErrorAction SilentlyContinue
$python312Available = $false

if ($launcher) {
    & $launcher.Source -3.12 --version 2>$null | Out-Null
    $python312Available = $LASTEXITCODE -eq 0
}

if (-not $python312Available) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw 'Install Python 3.12 from python.org or install winget, then launch NaeemDL-Windows.cmd again.'
    }
    & $winget.Source install --id Python.Python.3.12 --exact --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.12 could not be installed. Install it from python.org, then launch this script again.'
    }
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if (-not $launcher) {
        throw 'Python installed, but py.exe is not available yet. Restart Windows, then launch NaeemDL-Windows.cmd again.'
    }
    & $launcher.Source -3.12 --version 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.12 is not available yet. Restart Windows, then launch NaeemDL-Windows.cmd again.'
    }
}

if (-not (Test-Path $venvPython)) {
    & $launcher.Source -3.12 -m venv (Join-Path $repoRoot '.venv-windows')
    if ($LASTEXITCODE -ne 0) {
        throw 'Python 3.12 could not create the NaeemDL Windows environment.'
    }
}

$qtStatus = & $venvPython -c 'import importlib.util; package = importlib.util.find_spec("PySide6"); print("ready" if package and importlib.util.find_spec("PySide6.QtWidgets") else "missing")'
if ($LASTEXITCODE -ne 0 -or $qtStatus -ne 'ready') {
    & $venvPython -m pip install -r (Join-Path $PSScriptRoot 'requirements-windows.txt')
    if ($LASTEXITCODE -ne 0) {
        throw 'NaeemDL could not install its Windows interface dependencies.'
    }
}

Push-Location $repoRoot
try {
    & $venvPython -m desktop
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
