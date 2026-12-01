param([Parameter(Mandatory)][string]$Source,[switch]$ConfirmRestore)
if (-not $ConfirmRestore) { throw "Restoring replaces the live database. Pass -ConfirmRestore after verifying the backup." }
. "$PSScriptRoot/common.ps1"
$backup = (Resolve-Path -LiteralPath $Source).Path
Invoke-Local @('restore', $backup, '--confirm')
