param(
    [string]$PythonVersion = '3.13',
    [string]$CredentialPath
)
. "$PSScriptRoot/common.ps1"
$uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue
$node = Get-Command node.exe -ErrorAction SilentlyContinue
$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $uv -or -not $node -or -not $npm) {
    throw 'Install missing prerequisites using the Windows setup section in README.md, then reopen PowerShell.'
}
Invoke-Checked $uv.Source @('--version')
Invoke-Checked $node.Source @('--version')
Invoke-Checked $npm.Source @('--version')
$previousEnvironment = $env:UV_PROJECT_ENVIRONMENT
Push-Location $Root
try {
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $Root '.venv'
    Invoke-Checked $uv.Source @('sync', '--project', 'backend', '--locked', '--extra', 'dev', '--no-install-project', '--python', $PythonVersion, '--no-python-downloads')
    Invoke-Checked $ProjectPython @('--version')
    Invoke-Checked $npm.Source @('--prefix', 'frontend', 'ci')
    $options = @('setup')
    if ($CredentialPath) { $options += @('--credential-path', $CredentialPath) }
    Invoke-Local $options
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $previousEnvironment
    Pop-Location
}
