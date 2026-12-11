<#
.SYNOPSIS
  Installs the Box Beacon Windows agent as a Scheduled Task that runs every minute as SYSTEM.

.EXAMPLE
  # From an *elevated* PowerShell, in this folder:
  powershell -ExecutionPolicy Bypass -File .\install-task.ps1 -Url http://192.168.1.50:8080 -Token YOUR_AGENT_TOKEN

.EXAMPLE
  # Remove it again
  powershell -ExecutionPolicy Bypass -File .\install-task.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$Url,
    [string]$Token,
    [string]$Name = $env:COMPUTERNAME,
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$TaskName = 'Box Beacon Agent'
$InstallDir = Join-Path $env:ProgramData 'BoxBeacon'

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Please run this from an elevated (Run as administrator) PowerShell.'
}

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Output 'Box Beacon agent removed.'
    return
}
if (-not $Url -or -not $Token) { throw 'Usage: install-task.ps1 -Url http://server:8080 -Token YOUR_AGENT_TOKEN [-Name "Office PC"]' }

New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot 'boxbeacon-agent.ps1') $InstallDir -Force
@{ Url = $Url; Token = $Token; Name = $Name } | ConvertTo-Json | Set-Content (Join-Path $InstallDir 'config.json') -Encoding UTF8

# Lock the folder down: only SYSTEM and Administrators can read the token.
icacls $InstallDir /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' | Out-Null

$script = Join-Path $InstallDir 'boxbeacon-agent.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$taskPrincipal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $taskPrincipal -Description 'Sends health data to Box Beacon every minute' -Force | Out-Null

Write-Output 'Testing one report now...'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script
Write-Output "Installed. '$TaskName' will report every minute."
