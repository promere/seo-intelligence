param([string]$Destination)
. "$PSScriptRoot/common.ps1"
$options = @('backup')
if ($Destination) { $options += @('--destination', $Destination) }
Invoke-Local $options
