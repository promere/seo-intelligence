$ErrorActionPreference = 'Stop'
$script:Root = Split-Path -Parent $PSScriptRoot
$script:ProjectPython = Join-Path $Root '.venv/Scripts/python.exe'

function Invoke-Checked {
    param([string]$Executable, [string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE." }
}

function Invoke-Local {
    param([string[]]$Arguments)
    if (-not (Test-Path -LiteralPath $ProjectPython)) { throw 'Run scripts/setup-dev.ps1 first.' }
    Invoke-Checked $ProjectPython (@((Join-Path $PSScriptRoot 'local.py')) + $Arguments)
}
