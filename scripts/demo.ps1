param([ValidateSet('Start','Status','Stop')][string]$Action = 'Start')
. "$PSScriptRoot/common.ps1"
$previous = $env:SEO_DEMO
try {
    $env:SEO_DEMO = '1'
    if ($Action -eq 'Start') { Invoke-Local @('demo-setup') }
    Invoke-Local @($Action.ToLowerInvariant())
} finally {
    $env:SEO_DEMO = $previous
}
