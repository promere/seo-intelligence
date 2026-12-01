param([switch]$CheckGoogle)
. "$PSScriptRoot/common.ps1"
$options = @('status')
if ($CheckGoogle) { $options += '--check-google' }
Invoke-Local $options
