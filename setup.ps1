# Run at the repository root with Python 3.12.
param([string]$PythonExecutable)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($PythonExecutable) {
    & $PythonExecutable -m venv .venv
} else {
    py -3.12 -m venv .venv
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
exit $LASTEXITCODE
