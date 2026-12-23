<#
.SYNOPSIS
  Box Beacon agent for Windows. Nothing to install - uses built-in PowerShell 5.1+.

.DESCRIPTION
  Collects CPU, memory, disks, uptime, pending reboot, stopped automatic
  services, recent critical/error events and Microsoft Defender status, and
  sends one report to the Box Beacon server. Run it every minute with
  install-task.ps1 (a Scheduled Task running as SYSTEM).

  Settings come from parameters, or from config.json next to this script:
    { "Url": "http://192.168.1.50:8080", "Token": "...", "Name": "Office PC" }

.EXAMPLE
  .\boxbeacon-agent.ps1 -Url http://192.168.1.50:8080 -Token abc123 -Print
#>
[CmdletBinding()]
param(
    [string]$Url,
    [string]$Token,
    [string]$Name,
    [string]$Id,
    [int]$ErrorWindowMinutes = 60,
    [int]$SystemErrorWarn = 10,
    [string[]]$IgnoreServices = @(),
    [switch]$Print
)

$ErrorActionPreference = 'Stop'
$Version = '0.1.1'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ---- settings from config.json if not passed in
$configPath = Join-Path $PSScriptRoot 'config.json'
if (Test-Path $configPath) {
    $cfg = Get-Content $configPath -Raw | ConvertFrom-Json
    if (-not $Url -and $cfg.Url) { $Url = $cfg.Url }
    if (-not $Token -and $cfg.Token) { $Token = $cfg.Token }
    if (-not $Name -and $cfg.Name) { $Name = $cfg.Name }
    if ($cfg.IgnoreServices) { $IgnoreServices += $cfg.IgnoreServices }
}
if (-not $Name) { $Name = $env:COMPUTERNAME }
if (-not $Id) { $Id = ($env:COMPUTERNAME -replace '[^A-Za-z0-9_.-]', '-') }

# Services that are "Automatic" but normally sit stopped (trigger-start, updaters...)
$DefaultIgnore = @(
    'gupdate', 'gupdatem', 'GoogleUpdater*', 'edgeupdate', 'edgeupdatem', 'MicrosoftEdgeElevationService',
    'MapsBroker', 'sppsvc', 'RemoteRegistry', 'tiledatamodelsvc', 'WbioSrvc', 'CDPSvc', 'TrustedInstaller',
    'BITS', 'UsoSvc', 'wuauserv', 'ShellHWDetection', 'clr_optimization*', 'sedsvc', 'WaaSMedicSvc',
    'IntelAudioService', 'OneSyncSvc*', 'CDPUserSvc*', 'GameInput*', 'AdobeARMservice', 'Intel(R) TPM*'
)
$IgnoreServices += $DefaultIgnore

$issues = New-Object System.Collections.ArrayList
$notes = New-Object System.Collections.ArrayList
function Add-Issue($name, $level, $detail) { [void]$issues.Add(@{ name = $name; level = $level; detail = $detail }) }

# ---- core numbers
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$memPct = [math]::Round(100 * (1 - $os.FreePhysicalMemory / $os.TotalVisibleMemorySize), 1)
$uptime = [int]((Get-Date) - $os.LastBootUpTime).TotalSeconds

$disks = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size -gt 0 } | ForEach-Object {
    @{ mount = $_.DeviceID; percent = [math]::Round(100 * (1 - $_.FreeSpace / $_.Size), 1); total_bytes = [int64]$_.Size }
})

# This PC's address, on the connection that leads out. It must never cost the rest of the report.
$ip = $null
try {
    $way = Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
    $ip = (Get-NetIPAddress -InterfaceIndex $way.InterfaceIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress
} catch { }

# ---- pending reboot
$rebootKeys = @(
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending',
    'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'
)
if ($rebootKeys | Where-Object { Test-Path $_ }) { Add-Issue 'Reboot' 'warn' 'Reboot pending (Windows Update)' }
else { Add-Issue 'Reboot' 'ok' 'No reboot pending' }

# ---- automatic services that are not running
$stopped = @(Get-CimInstance Win32_Service -Filter "StartMode='Auto' AND State<>'Running'" | Where-Object {
    $svc = $_
    -not $svc.DelayedAutoStart -and -not ($IgnoreServices | Where-Object { $svc.Name -like $_ })
})
if ($stopped.Count -gt 0) {
    Add-Issue 'Services' 'warn' ("Stopped: " + (($stopped | Select-Object -First 8 | ForEach-Object { $_.DisplayName }) -join ', '))
} else { Add-Issue 'Services' 'ok' 'All automatic services running' }

# ---- event log: critical events and a flood of errors
$since = (Get-Date).AddMinutes(-$ErrorWindowMinutes)
try {
    $critical = @(Get-WinEvent -FilterHashtable @{ LogName = 'System', 'Application'; Level = 1; StartTime = $since } -ErrorAction SilentlyContinue)
    $errors = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Level = 2; StartTime = $since } -ErrorAction SilentlyContinue)
    if ($critical.Count -gt 0) { Add-Issue 'Critical events' 'crit' "$($critical.Count) in the last $ErrorWindowMinutes min" }
    if ($errors.Count -ge $SystemErrorWarn) { Add-Issue 'System errors' 'warn' "$($errors.Count) in the last $ErrorWindowMinutes min" }
    elseif ($critical.Count -eq 0) { Add-Issue 'Event log' 'ok' "$($errors.Count) system errors in the last $ErrorWindowMinutes min" }
    ($critical + $errors) | Select-Object -First 8 | ForEach-Object {
        $msg = ($_.Message -split "`r?`n")[0]
        if ($msg.Length -gt 200) { $msg = $msg.Substring(0, 200) }
        [void]$notes.Add("$($_.TimeCreated.ToString('HH:mm')) [$($_.ProviderName)] $msg")
    }
} catch { Add-Issue 'Event log' 'unknown' "Could not read: $($_.Exception.Message)" }

# ---- Microsoft Defender (skipped quietly if another antivirus is in charge)
try {
    $mp = Get-MpComputerStatus -ErrorAction Stop
    if (-not $mp.RealTimeProtectionEnabled) { Add-Issue 'Defender' 'crit' 'Real-time protection is OFF' }
    elseif ($mp.AntivirusSignatureAge -gt 3) { Add-Issue 'Defender' 'warn' "Signatures $($mp.AntivirusSignatureAge) days old" }
    else { Add-Issue 'Defender' 'ok' "On, signatures $($mp.AntivirusSignatureAge) day(s) old" }
} catch { }

$report = @{
    id            = $Id
    name          = $Name
    type          = 'windows'
    hostname      = $env:COMPUTERNAME
    os            = "$($os.Caption) ($($os.Version))"
    model         = "$($cs.Manufacturer) $($cs.Model)".Trim()
    ip            = $ip
    uptime_s      = $uptime
    agent_version = "powershell $Version"
    metrics       = @{ cpu_percent = $cpu; mem_percent = $memPct }
    disks         = $disks
    issues        = $issues
    notes         = $notes
    info          = @{ 'Logged-on user' = $cs.UserName; 'Memory' = "{0:N1} GB" -f ($cs.TotalPhysicalMemory / 1GB) }
}
$json = $report | ConvertTo-Json -Depth 6

if ($Print) { $json; return }
if (-not $Url -or -not $Token) { throw 'Url and Token are required (parameters or config.json)' }

$result = Invoke-RestMethod -Uri ($Url.TrimEnd('/') + '/api/agent/report') -Method Post -Body $json `
    -ContentType 'application/json' -Headers @{ Authorization = "Bearer $Token" } -TimeoutSec 20 -UseBasicParsing
Write-Output "Sent - status $($result.status)"
