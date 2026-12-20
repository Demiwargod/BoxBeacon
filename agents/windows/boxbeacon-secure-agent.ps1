<#
.SYNOPSIS
  Box Beacon secure agent for Windows: sends this PC's hardware readings to your
  Box Beacon over an encrypted connection, using this PC's own certificate.

.DESCRIPTION
  What it does:
    -Install    makes this PC's own key (kept in its security chip when it has
                one, and never sent anywhere), asks Box Beacon to sign a
                certificate for it using the one-time code, checks Box Beacon's
                fingerprint, then sets up a Scheduled Task that reports every minute.
    (no switch) collects the hardware readings and sends one report. Renews this
                PC's certificate by itself when Box Beacon says it's due.
    -Print      shows the report it would send, without sending it.
    -Uninstall  removes the task, this PC's certificate and key, and the files.

  What uses it: the one line from Box Beacon's Settings -> Windows agents
  downloads it and runs it with -Install. After that the Scheduled Task
  "Box Beacon Secure Agent" runs it every minute, as SYSTEM.

  What it needs: Windows 10 or 11 (or Windows Server 2016 or later) with the
  built-in Windows PowerShell 5.1. Administrator rights to install. Nothing to download.

.EXAMPLE
  # Normally you paste the line from Settings instead; it fills all of these in.
  powershell -ExecutionPolicy Bypass -File .\boxbeacon-secure-agent.ps1 -Install -Server http://192.168.10.117:8090 -Code 418-207-935 -Fingerprint 'AB12 CD34 ...'
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [string]$Server,
    [string]$Code,
    [string]$Fingerprint,
    [switch]$Print,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$Version = '1.1.2'
$TaskName = 'Box Beacon Secure Agent'
$InstallDir = Join-Path $env:ProgramData 'BoxBeacon\SecureAgent'
$ConfigFile = Join-Path $InstallDir 'config.json'
$LogFile = Join-Path $InstallDir 'agent.log'
# Box Beacon only accepts TLS 1.2 or newer; Windows PowerShell 5.1 needs telling to use it.
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ------------------------------------------------------------------ small helpers
function Write-AgentLog {
    <# Add a line to agent.log, keeping only the last 200 lines so it never grows big. #>
    param([string]$Message)
    if (-not (Test-Path $InstallDir)) { return }
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Message
    $lines = @()
    if (Test-Path $LogFile) { $lines = @(Get-Content $LogFile -Tail 199) }
    Set-Content -Path $LogFile -Value ($lines + $line) -Encoding UTF8
}

function Test-Administrator {
    <# True when this PowerShell was opened with "Run as administrator". #>
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function ConvertTo-Certificate {
    <# Turn PEM text (-----BEGIN CERTIFICATE----- ...) into a certificate object. #>
    param([string]$Pem)
    $body = ($Pem -replace '-----[^-]+-----', '') -replace '\s', ''
    # The comma makes PowerShell pass the bytes as one argument, not one argument per byte.
    return New-Object Security.Cryptography.X509Certificates.X509Certificate2 (, [Convert]::FromBase64String($body))
}

function Get-KeyFingerprint {
    <# The fingerprint people compare: the first 16 bytes of SHA-256 of the raw public key, in groups of 4. #>
    param([Security.Cryptography.X509Certificates.X509Certificate2]$Certificate)
    $hash = [Security.Cryptography.SHA256]::Create().ComputeHash($Certificate.PublicKey.EncodedKeyValue.RawData)
    $hex = -join ($hash[0..15] | ForEach-Object { $_.ToString('X2') })
    return (($hex -split '(.{4})' | Where-Object { $_ }) -join ' ')
}

function Format-Fingerprint {
    <# Fingerprints are compared without spaces or small letters, so either way of typing them matches. #>
    param([string]$Text)
    return ($Text -replace '\s', '').ToUpperInvariant()
}

function Get-ErrorDetail {
    <# The message Box Beacon sent back with a refusal, or Windows' own message if there wasn't one. #>
    param($ErrorRecord)
    # Invoke-RestMethod keeps the reply in ErrorDetails.
    if ($ErrorRecord.ErrorDetails -and $ErrorRecord.ErrorDetails.Message) {
        try { return ($ErrorRecord.ErrorDetails.Message | ConvertFrom-Json).detail } catch { return $ErrorRecord.ErrorDetails.Message }
    }
    # A .NET call wraps the web error inside another one, so look through each layer for the reply.
    $exception = $ErrorRecord.Exception
    $innermost = $exception
    while ($exception) {
        if ($exception.Response) {
            try {
                $text = (New-Object IO.StreamReader $exception.Response.GetResponseStream()).ReadToEnd()
                $detail = ($text | ConvertFrom-Json).detail
                if ($detail) { return $detail }
            } catch { }
        }
        $innermost = $exception
        $exception = $exception.InnerException
    }
    return $innermost.Message
}

# ------------------------------------------------------------------ this PC's key and certificate
function New-KeyAndRequest {
    <#
      Make this PC's own key and a certificate request for it, with Windows' built-in certreq.
      The key can't be copied off the PC (Exportable = FALSE). It goes in the PC's security
      chip (TPM) when there is one, otherwise in Windows' protected key store.
    #>
    param([string]$Folder)
    $inf = Join-Path $Folder 'request.inf'
    $csr = Join-Path $Folder 'request.csr'
    foreach ($provider in 'Microsoft Platform Crypto Provider', 'Microsoft Software Key Storage Provider') {
        Remove-Item $csr -ErrorAction SilentlyContinue
        @"
[Version]
Signature = "`$Windows NT`$"

[NewRequest]
Subject = "CN=Box Beacon agent"
KeyAlgorithm = RSA
KeyLength = 2048
Exportable = FALSE
MachineKeySet = TRUE
ProviderName = "$provider"
RequestType = PKCS10
HashAlgorithm = sha256
KeyUsage = 0x80
FriendlyName = "Box Beacon agent"
"@ | Set-Content -Path $inf -Encoding ASCII
        & certreq.exe -new -q -machine $inf $csr | Out-Null
        if ($LASTEXITCODE -eq 0 -and (Test-Path $csr)) {
            Remove-Item $inf
            # ReadAllText gives plain text. Get-Content would add hidden properties (the file's path
            # and more) that ConvertTo-Json sends too, turning the request into something unreadable.
            $text = [IO.File]::ReadAllText($csr)
            Remove-Item $csr
            return @{ Request = $text; Where = $provider }
        }
    }
    throw 'Windows could not make a key for this PC (certreq failed). Make sure PowerShell was opened as administrator, then try again.'
}

function Install-SignedCertificate {
    <#
      Put the certificate Box Beacon signed into the computer's store, joined to the key made
      for it. Returns its thumbprint.

      Windows normally refuses to store a certificate from an authority it doesn't trust, and
      Box Beacon's authority is deliberately NOT added to the PC's trusted authorities (that
      would let it vouch for any website). This agent checks Box Beacon by its fingerprint
      instead. So:
        1. First, Windows' certificate API with AllowUntrustedRoot (4), which is made for this.
        2. If Windows still refuses (it can when it can't find the authority at all), add the
           certificate with .NET and join it to the key directly. No trust check is involved,
           and nothing about what this PC trusts changes.
    #>
    param([string]$Pem)
    $signed = ConvertTo-Certificate $Pem
    $publicKey = [Convert]::ToBase64String($signed.PublicKey.EncodedKeyValue.RawData)
    $sameKey = { param($cert) [Convert]::ToBase64String($cert.PublicKey.EncodedKeyValue.RawData) -eq $publicKey }.GetNewClosure()

    $why = ''
    try {
        $enrol = New-Object -ComObject X509Enrollment.CX509Enrollment
        $enrol.Initialize(2)                        # 2 = for this computer, not one user
        $enrol.InstallResponse(4, $Pem, 0, '')      # 4 = AllowUntrustedRoot; 0 = base64 with header
    } catch {
        $why = $_.Exception.Message
    }

    $installed = Get-Item "Cert:\LocalMachine\My\$($signed.Thumbprint)" -ErrorAction SilentlyContinue
    if (-not $installed -or -not $installed.HasPrivateKey) {
        # certreq left a placeholder in the REQUEST store that knows where the key is kept.
        $pending = Get-ChildItem Cert:\LocalMachine\REQUEST -ErrorAction SilentlyContinue |
            Where-Object { & $sameKey $_ } | Select-Object -First 1
        if (-not $pending) {
            throw "Windows could not store the certificate Box Beacon signed ($why). The key made for it was not found. Remove this PC in Settings, add it again, and run the new line."
        }
        try {
            $key = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($pending)
            $withKey = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::CopyWithPrivateKey($signed, $key)
            $store = New-Object Security.Cryptography.X509Certificates.X509Store('My', 'LocalMachine')
            $store.Open('ReadWrite')
            try { $store.Add($withKey) } finally { $store.Close() }
        } catch {
            throw "Windows could not store the certificate Box Beacon signed ($why; then: $($_.Exception.Message)). Remove this PC in Settings, add it again, and run the new line."
        }
        # The placeholder is no longer needed. Its key now belongs to the stored certificate, so keep the key.
        Remove-Item $pending.PSPath -ErrorAction SilentlyContinue
        $installed = Get-Item "Cert:\LocalMachine\My\$($signed.Thumbprint)" -ErrorAction SilentlyContinue
    }
    if (-not $installed -or -not $installed.HasPrivateKey) {
        throw 'Windows stored the certificate but not with its key. Remove this PC in Settings, add it again, and run the new line.'
    }

    # Tidy up: placeholders left by earlier attempts that never finished, with their keys.
    # Never the one for the key just used.
    Get-ChildItem Cert:\LocalMachine\REQUEST -ErrorAction SilentlyContinue |
        Where-Object { $_.Subject -eq 'CN=Box Beacon agent' -and -not (& $sameKey $_) } |
        ForEach-Object { Remove-Item $_.PSPath -DeleteKey -ErrorAction SilentlyContinue }
    return $signed.Thumbprint
}

# ------------------------------------------------------------------ talking to Box Beacon
function Get-AgentConfig {
    <# The settings saved at install: where to report, this PC's certificate, and Box Beacon's fingerprint. #>
    if (-not (Test-Path $ConfigFile)) { throw 'This PC is not set up yet. Run the install line from Box Beacon Settings -> Windows agents.' }
    return Get-Content $ConfigFile -Raw | ConvertFrom-Json
}

function Invoke-BoxBeacon {
    <#
      Send a request over the encrypted connection. Both sides show a certificate:
      this PC shows its own, and only goes ahead if Box Beacon's certificate was
      signed by the agent key whose fingerprint was checked at install.
    #>
    param($Config, [string]$Path, $Body)
    $mine = Get-Item ('Cert:\LocalMachine\My\' + $Config.Thumbprint) -ErrorAction SilentlyContinue
    if (-not $mine) { throw "This PC's Box Beacon certificate is missing. Remove the PC in Settings, add it again and run the new line." }
    $ca = ConvertTo-Certificate $Config.CaCertificate
    $pinned = Format-Fingerprint $Config.Fingerprint

    $request = [Net.HttpWebRequest]::Create($Config.ReportUrl.TrimEnd('/') + $Path)
    $request.Timeout = 20000
    $request.ClientCertificates.Add($mine) | Out-Null
    # Windows doesn't know the agent key, so this decides whether to trust Box Beacon's
    # certificate: it must chain up to a key with the fingerprint checked at install.
    # GetNewClosure keeps $ca and $pinned with the check, for when Windows runs it.
    $request.ServerCertificateValidationCallback = {
        param($source, $certificate, $chain, $problems)
        try {
            $check = New-Object Security.Cryptography.X509Certificates.X509Chain
            $check.ChainPolicy.RevocationMode = 'NoCheck'
            $check.ChainPolicy.VerificationFlags = 'AllowUnknownCertificateAuthority'
            [void]$check.ChainPolicy.ExtraStore.Add($ca)
            $leaf = New-Object Security.Cryptography.X509Certificates.X509Certificate2 $certificate
            if (-not $check.Build($leaf) -or $check.ChainElements.Count -lt 2) { return $false }
            $top = $check.ChainElements[$check.ChainElements.Count - 1].Certificate
            $hash = [Security.Cryptography.SHA256]::Create().ComputeHash($top.PublicKey.EncodedKeyValue.RawData)
            $hex = -join ($hash[0..15] | ForEach-Object { $_.ToString('X2') })
            return $hex -eq $pinned
        } catch { return $false }
    }.GetNewClosure()

    if ($null -ne $Body) {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 6 -Compress))
        $request.Method = 'POST'
        $request.ContentType = 'application/json'
        $request.ContentLength = $bytes.Length
        $stream = $request.GetRequestStream()
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Close()
    } else {
        $request.Method = 'GET'
    }
    $response = $request.GetResponse()
    try {
        $text = (New-Object IO.StreamReader $response.GetResponseStream()).ReadToEnd()
    } finally { $response.Close() }
    return $text | ConvertFrom-Json
}

# ------------------------------------------------------------------ hardware readings
function Get-HardwareReport {
    <# Raw readings only: Box Beacon decides what is OK, amber or red. Anything Windows won't say is left out. #>
    $os = Get-CimInstance Win32_OperatingSystem
    $cs = Get-CimInstance Win32_ComputerSystem
    $processors = @(Get-CimInstance Win32_Processor)

    # CPU temperature: many PCs report it through ACPI, in tenths of a degree above absolute zero.
    $cpuTemp = $null
    try {
        $zones = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop)
        $readings = @($zones | ForEach-Object { ($_.CurrentTemperature / 10) - 273.15 } | Where-Object { $_ -gt 5 -and $_ -lt 125 })
        if ($readings.Count) { $cpuTemp = [math]::Round(($readings | Measure-Object -Maximum).Maximum, 1) }
    } catch { }

    # Graphics: names from Windows; load is the busiest card's 3D engine, from Windows' own counters.
    $gpus = @(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Basic Display|Remote Display|Mirror' } |
        Select-Object -First 4 | ForEach-Object { @{ name = $_.Name } })
    $gpuLoad = $null
    try {
        $samples = (Get-Counter '\GPU Engine(*engtype_3D)\Utilization Percentage' -ErrorAction Stop).CounterSamples
        $byCard = $samples | Group-Object { if ($_.InstanceName -match 'luid_\w+_\w+') { $Matches[0] } else { 'card' } }
        $busiest = ($byCard | ForEach-Object { ($_.Group | Measure-Object -Property CookedValue -Sum).Sum } | Measure-Object -Maximum).Maximum
        if ($null -ne $busiest) { $gpuLoad = [math]::Round([math]::Min($busiest, 100), 1) }
    } catch { }

    $volumes = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size -gt 0 } | ForEach-Object {
        @{ mount = $_.DeviceID; used_percent = [math]::Round(100 * (1 - $_.FreeSpace / $_.Size), 1); total_bytes = [int64]$_.Size }
    })

    # Physical drives: Windows' own health verdict, plus wear and temperature where the drive reports them.
    $disks = @()
    try {
        $disks = @(Get-PhysicalDisk | Select-Object -First 16 | ForEach-Object {
            $reliability = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue
            @{
                name         = $_.FriendlyName
                media        = "$($_.MediaType)" -replace 'Unspecified', ''
                health       = "$($_.HealthStatus)"
                wear_percent = if ($reliability -and $null -ne $reliability.Wear) { [int]$reliability.Wear } else { $null }
                temp_c       = if ($reliability -and $reliability.Temperature) { [int]$reliability.Temperature } else { $null }
            }
        })
    } catch { }

    # Battery (laptops): how much it holds now compared with when new, and its charge cycles.
    $battery = $null
    $cell = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cell) {
        $battery = @{ charge_percent = $cell.EstimatedChargeRemaining; plugged_in = ($cell.BatteryStatus -eq 2) }
        try {
            $full = (Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1).FullChargedCapacity
            $design = (Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData -ErrorAction Stop | Select-Object -First 1).DesignedCapacity
            if ($full -and $design) { $battery.health_percent = [math]::Round(100 * $full / $design, 1) }
            $cycles = (Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount -ErrorAction Stop | Select-Object -First 1).CycleCount
            if ($cycles) { $battery.cycles = $cycles }
        } catch { }
    }

    # Network adapters that are connected: their speed, and errors since Windows started.
    $network = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | Select-Object -First 8 | ForEach-Object {
        $stats = Get-NetAdapterStatistics -Name $_.Name -ErrorAction SilentlyContinue
        @{
            name       = $_.Name
            speed_mbps = [math]::Round($_.Speed / 1000000)
            errors     = if ($stats) { [int64]$stats.ReceivedPacketErrors + [int64]$stats.OutboundPacketErrors } else { 0 }
        }
    })

    $reasons = @()
    if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') { $reasons += 'Windows Update' }
    if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') { $reasons += 'Windows features or updates' }

    $ip = (Get-NetIPConfiguration -ErrorAction SilentlyContinue |
           Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
           Select-Object -First 1).IPv4Address.IPAddress

    return @{
        agent_version    = "secure $Version"
        hostname         = $env:COMPUTERNAME
        os               = "$($os.Caption) ($($os.Version))"
        model            = "$($cs.Manufacturer) $($cs.Model)".Trim()
        cpu_name         = ($processors | Select-Object -First 1).Name
        ip               = $ip
        uptime_s         = [int]((Get-Date) - $os.LastBootUpTime).TotalSeconds
        cpu              = @{ load_percent = ($processors | Measure-Object -Property LoadPercentage -Average).Average; temp_c = $cpuTemp }
        memory           = @{ used_percent = [math]::Round(100 * (1 - $os.FreePhysicalMemory / $os.TotalVisibleMemorySize), 1); total_bytes = [int64]$cs.TotalPhysicalMemory }
        gpus             = $gpus
        gpu_load_percent = $gpuLoad
        volumes          = $volumes
        disks            = $disks
        battery          = $battery
        network          = $network
        restart_pending  = ($reasons.Count -gt 0)
        restart_reasons  = $reasons
    }
}

# ------------------------------------------------------------------ the three jobs: install, report, uninstall
function Install-BoxBeacon {
    <# Set this PC up: key, certificate, fingerprint check, then the Scheduled Task. #>
    if (-not (Test-Administrator)) { throw 'Open PowerShell with "Run as administrator", then paste the line again.' }
    if (-not $Server -or -not $Code -or -not $Fingerprint) {
        throw 'Copy the whole line from Box Beacon Settings -> Windows agents: it has the address, the code and the fingerprint.'
    }
    $Server = $Server.TrimEnd('/')
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    # Only SYSTEM and administrators may read this folder.
    icacls $InstallDir /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' | Out-Null

    Write-Output 'Making this PC''s own key...'
    $made = New-KeyAndRequest -Folder $InstallDir
    Write-Output "  Key kept in: $($made.Where)"

    Write-Output "Asking Box Beacon at $Server for this PC's certificate..."
    $body = @{ code = $Code; csr = $made.Request; hostname = $env:COMPUTERNAME } | ConvertTo-Json
    try {
        $joined = Invoke-RestMethod -Uri "$Server/api/enrol" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 30 -UseBasicParsing
    } catch {
        throw "Box Beacon said no: $(Get-ErrorDetail $_)"
    }

    # The check that this really is your Box Beacon: the fingerprint from Settings must match.
    $ca = ConvertTo-Certificate $joined.ca_certificate
    $actual = Get-KeyFingerprint $ca
    Write-Output ''
    Write-Output "  Fingerprint in Settings:   $Fingerprint"
    Write-Output "  Fingerprint of the server: $actual"
    if ((Format-Fingerprint $actual) -ne (Format-Fingerprint $Fingerprint)) {
        Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        throw 'The fingerprints do not match, so this is not your Box Beacon. Nothing was installed. Check the address in the line, and remove this PC in Settings.'
    }
    Write-Output '  They match: this is your Box Beacon.'
    Write-Output ''

    $thumbprint = Install-SignedCertificate -Pem $joined.certificate
    Copy-Item -LiteralPath $PSCommandPath -Destination (Join-Path $InstallDir 'boxbeacon-secure-agent.ps1') -Force
    @{
        ReportUrl     = $joined.report_url
        Thumbprint    = $thumbprint
        CaCertificate = $joined.ca_certificate
        Fingerprint   = $actual
        PcId          = $joined.pc_id
        Name          = $joined.name
    } | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8

    $script = Join-Path $InstallDir 'boxbeacon-secure-agent.ps1'
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'Sends hardware readings to Box Beacon every minute, encrypted' -Force | Out-Null

    Write-Output "Checking the encrypted connection to $($joined.report_url)..."
    try {
        $config = Get-AgentConfig
        $hello = Invoke-BoxBeacon -Config $config -Path '/v1/hello'
        $sent = Invoke-BoxBeacon -Config $config -Path '/v1/report' -Body (Get-HardwareReport)
        Write-Output "Done. Box Beacon knows this PC as '$($hello.name)', and its first report shows: $($sent.status)."
        Write-Output "It reports every minute from now on. Its card is under Hardware -> Computers."
    } catch {
        Write-Output "Installed, but the encrypted connection didn't work yet: $(Get-ErrorDetail $_)"
        Write-Output "Check this PC can reach $($joined.report_url) (the agent port must be open on the Box Beacon machine)."
        Write-Output 'It keeps trying every minute.'
    }
}

function Send-Report {
    <# One report. Renews the certificate when Box Beacon says it's due. Problems go in agent.log. #>
    $config = Get-AgentConfig
    try {
        $answer = Invoke-BoxBeacon -Config $config -Path '/v1/report' -Body (Get-HardwareReport)
        Write-Output "Sent - status $($answer.status)"
        if ($answer.renew) { Update-Certificate -Config $config }
    } catch {
        Write-AgentLog "Report not sent: $(Get-ErrorDetail $_)"
        throw
    }
}

function Update-Certificate {
    <# A new key and certificate before the old one runs out. The old one is deleted once the new one is stored. #>
    param($Config)
    $made = New-KeyAndRequest -Folder $InstallDir
    $answer = Invoke-BoxBeacon -Config $Config -Path '/v1/renew' -Body @{ csr = $made.Request }
    $thumbprint = Install-SignedCertificate -Pem $answer.certificate
    $old = $Config.Thumbprint
    $Config.Thumbprint = $thumbprint
    $Config | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8
    Remove-Item "Cert:\LocalMachine\My\$old" -DeleteKey -ErrorAction SilentlyContinue
    Write-AgentLog 'Certificate renewed.'
}

function Uninstall-BoxBeacon {
    <# Remove everything this agent added to the PC. #>
    if (-not (Test-Administrator)) { throw 'Open PowerShell with "Run as administrator" to remove the agent.' }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    if (Test-Path $ConfigFile) {
        $config = Get-AgentConfig
        Remove-Item "Cert:\LocalMachine\My\$($config.Thumbprint)" -DeleteKey -ErrorAction SilentlyContinue
    }
    Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Output 'Box Beacon secure agent removed. Remove the PC in Settings too, if you haven''t.'
}

if ($Install) { Install-BoxBeacon }
elseif ($Uninstall) { Uninstall-BoxBeacon }
elseif ($Print) { Get-HardwareReport | ConvertTo-Json -Depth 6 }
else { Send-Report }
