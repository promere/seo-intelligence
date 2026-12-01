param([switch]$Browser)
. "$PSScriptRoot/common.ps1"
$options = @('test')
if ($Browser) { $options += '--browser' }
Invoke-Local $options
