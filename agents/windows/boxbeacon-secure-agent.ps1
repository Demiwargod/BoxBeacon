<#
.SYNOPSIS
  Box Beacon secure agent for Windows: sends this PC's hardware readings to your
  Box Beacon over an encrypted connection, using this PC's own certificate.

.DESCRIPTION
  What it does:
    -Install    makes this PC's own key (kept in its security chip when it has
                one, and never sent anywhere), asks Box Beacon to sign a
                certificate for it using the one-time code, checks Box Beacon's
                fingerprint, then sets up a Scheduled Task that runs this every minute.
    (no switch) reads how this PC is doing. It sends everything once, and from
                then on only speaks when something has changed, or every couple of
                minutes to say it's still there. Whatever it doesn't mention is
                as it was. Renews this PC's certificate when Box Beacon says
                it's due. Four times a day it also asks Windows which updates
                it has found and not installed yet.
    -Print      shows the report it would send, without sending it.
    -Uninstall  removes the task, this PC's certificate and key, and the files.

  It can't be told to do anything, with one exception: fetching a newer version
  of itself, and then only from Box Beacon's official releases. See "keeping
  itself up to date" below.

  What uses it: the one line from Box Beacon's Settings -> Agents downloads it
  and runs it with -Install. After that the Scheduled Task "Box Beacon Secure
  Agent" runs it every minute, as SYSTEM.

  What it needs: Windows 10 or 11 (or Windows Server 2016 or later) with the
  built-in Windows PowerShell 5.1. Administrator rights to install. Nothing to download.

.EXAMPLE
  # Normally you paste the line from Settings instead; it fills all of these in.
  powershell -ExecutionPolicy Bypass -File .\boxbeacon-secure-agent.ps1 -Install -Server http://192.168.1.50:8080 -Code 418-207-935 -Fingerprint 'AB12 CD34 ...'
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
$Version = '2.2.0'
$TaskName = 'Box Beacon Secure Agent'
$InstallDir = Join-Path $env:ProgramData 'BoxBeacon\SecureAgent'
$Program = Join-Path $InstallDir 'boxbeacon-secure-agent.ps1'
$ConfigFile = Join-Path $InstallDir 'config.json'
$KnownFile = Join-Path $InstallDir 'known.json'              # what Box Beacon already knows
$UpdatesFile = Join-Path $InstallDir 'updates.json'          # the updates that were waiting when Windows was last asked
$ProblemFile = Join-Path $InstallDir 'update-problem.json'   # why the last new version didn't work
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
    if (-not (Test-Path $ConfigFile)) { throw 'This PC is not set up yet. Run the install line from Box Beacon Settings -> Agents.' }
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
function Get-Safely {
    <# One reading, or nothing when Windows won't give it on this PC. That mustn't cost the rest of the report. #>
    param([scriptblock]$Read)
    try { & $Read } catch { }
}

function Get-HardwareReport {
    <# Raw readings only: Box Beacon decides what is OK, amber or red. Anything Windows won't say is left out. #>
    $os = Get-Safely { Get-CimInstance Win32_OperatingSystem }
    $cs = Get-Safely { Get-CimInstance Win32_ComputerSystem }
    $processors = @(Get-Safely { Get-CimInstance Win32_Processor })
    $load = Get-Safely { ($processors | Measure-Object -Property LoadPercentage -Average).Average }
    $memory = Get-Safely {
        @{ used_percent = [math]::Round(100 * (1 - $os.FreePhysicalMemory / $os.TotalVisibleMemorySize), 1); total_bytes = [int64]$cs.TotalPhysicalMemory }
    }

    # CPU temperature: many PCs report it through ACPI, in tenths of a degree above absolute zero.
    $cpuTemp = Get-Safely {
        $zones = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature)
        $readings = @($zones | ForEach-Object { ($_.CurrentTemperature / 10) - 273.15 } | Where-Object { $_ -gt 5 -and $_ -lt 125 })
        if ($readings.Count) { [math]::Round(($readings | Measure-Object -Maximum).Maximum, 1) }
    }

    # Graphics: names from Windows; load is the busiest card's 3D engine, from Windows' own counters.
    $gpus = @(Get-Safely {
        Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Basic Display|Remote Display|Mirror' } |
            Select-Object -First 4 | ForEach-Object { @{ name = $_.Name } }
    })
    $gpuLoad = Get-Safely {
        $samples = (Get-Counter '\GPU Engine(*engtype_3D)\Utilization Percentage').CounterSamples
        $byCard = $samples | Group-Object { if ($_.InstanceName -match 'luid_\w+_\w+') { $Matches[0] } else { 'card' } }
        $busiest = ($byCard | ForEach-Object { ($_.Group | Measure-Object -Property CookedValue -Sum).Sum } | Measure-Object -Maximum).Maximum
        if ($null -ne $busiest) { [math]::Round([math]::Min($busiest, 100), 1) }
    }

    $volumes = @(Get-Safely {
        Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Where-Object { $_.Size -gt 0 } | ForEach-Object {
            @{ mount = $_.DeviceID; used_percent = [math]::Round(100 * (1 - $_.FreeSpace / $_.Size), 1); total_bytes = [int64]$_.Size }
        }
    })

    # Physical drives: Windows' own health verdict, plus wear and temperature where the drive reports them.
    $disks = @(Get-Safely {
        Get-PhysicalDisk | Select-Object -First 16 | ForEach-Object {
            $reliability = $_ | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue
            @{
                name         = $_.FriendlyName
                media        = "$($_.MediaType)" -replace 'Unspecified', ''
                health       = "$($_.HealthStatus)"
                wear_percent = if ($reliability -and $null -ne $reliability.Wear) { [int]$reliability.Wear } else { $null }
                temp_c       = if ($reliability -and $reliability.Temperature) { [int]$reliability.Temperature } else { $null }
            }
        }
    })

    # Battery (laptops): how much it holds now compared with when new, and its charge cycles.
    $battery = $null
    $cell = Get-Safely { Get-CimInstance Win32_Battery | Select-Object -First 1 }
    if ($cell) {
        $battery = @{ charge_percent = $cell.EstimatedChargeRemaining; plugged_in = ($cell.BatteryStatus -eq 2) }
        $full = Get-Safely { (Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1).FullChargedCapacity }
        $design = Get-Safely { (Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData | Select-Object -First 1).DesignedCapacity }
        if ($full -and $design) { $battery.health_percent = [math]::Round(100 * $full / $design, 1) }
        $cycles = Get-Safely { (Get-CimInstance -Namespace root/wmi -ClassName BatteryCycleCount | Select-Object -First 1).CycleCount }
        if ($cycles) { $battery.cycles = $cycles }
    }

    # Network adapters that are connected: their speed, and errors since Windows started.
    $network = @(Get-Safely {
        Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' } | Select-Object -First 8 | ForEach-Object {
            $stats = Get-NetAdapterStatistics -Name $_.Name -ErrorAction SilentlyContinue
            @{
                name       = $_.Name
                speed_mbps = [math]::Round($_.Speed / 1000000)
                errors     = if ($stats) { [int64]$stats.ReceivedPacketErrors + [int64]$stats.OutboundPacketErrors } else { 0 }
            }
        }
    })

    # This PC's address, on the connection that leads out of the office. (Get-NetIPConfiguration would
    # say it in one go, but on some PCs it trips over the network adapters and gives an error instead.)
    $ip = Get-Safely {
        $way = Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
        (Get-NetIPAddress -InterfaceIndex $way.InterfaceIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress
    }

    $upFor = Get-Safely { [int]((Get-Date) - $os.LastBootUpTime).TotalSeconds }
    $reasons = @()
    if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired') { $reasons += 'Windows Update' }
    if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') { $reasons += 'Windows features or updates' }

    return @{
        agent_version    = "secure $Version"
        can_update       = $true
        update_problem   = Get-UpdateProblem
        hostname         = $env:COMPUTERNAME
        os               = if ($os) { "$($os.Caption) ($($os.Version))" } else { 'Windows' }
        model            = "$($cs.Manufacturer) $($cs.Model)".Trim()
        cpu_name         = ($processors | Select-Object -First 1).Name
        ip               = $ip
        uptime_s         = $upFor
        cpu              = @{ load_percent = $load; temp_c = $cpuTemp }
        memory           = $memory
        gpus             = $gpus
        gpu_load_percent = $gpuLoad
        volumes          = $volumes
        disks            = $disks
        battery          = $battery
        network          = $network
        restart_pending  = ($reasons.Count -gt 0)
        restart_reasons  = $reasons
        updates          = Get-WaitingUpdates $upFor
    }
}

# ------------------------------------------------------------------ updates waiting to be installed
$AskEvery = 6 * 3600    # seconds

function Get-WaitingUpdates {
    <#
      The updates Windows has found but not installed yet, and when it last looked for any.
      It's Windows' own list from its own last check: nothing is looked for, downloaded or installed here.
      Windows can take a while to answer, so it's asked four times a day and after a restart, and the
      answer is kept in a file in between.
    #>
    param($UpFor)
    $kept = Get-Safely { Get-Content $UpdatesFile -Raw | ConvertFrom-Json }
    $age = if ($kept -and (Test-Number $kept.asked)) { (Get-Now) - $kept.asked } else { -1 }
    $restarted = (Test-Number $UpFor) -and $age -gt $UpFor
    if ($age -ge 0 -and $age -lt $AskEvery -and -not $restarted) { return $kept.updates }

    # In a job of its own, so if Windows Update is stuck, the rest of the report still goes out.
    $found = $null
    $job = Get-Safely {
        Start-Job -ScriptBlock {
            $searcher = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher()
            $searcher.Online = $false
            $names = @()
            foreach ($update in $searcher.Search('IsInstalled=0 and IsHidden=0').Updates) {
                $kinds = @($update.Categories | ForEach-Object { $_.CategoryID })
                # Left out: optional ones, ones that only need a restart, and virus definitions, which come every day and look after themselves.
                if ($update.BrowseOnly -or $update.RebootRequired -or $kinds -contains 'e0789628-ce08-4437-be74-2495b842f43b') { continue }
                $names += @{ name = "$($update.Title)"; security = [bool]($update.MsrcSeverity -or $kinds -contains '0fa1201d-4330-4fa8-8ae9-b877473b6441') }
            }
            $looked = (New-Object -ComObject Microsoft.Update.AutoUpdate).Results.LastSearchSuccessDate
            $seconds = if ($looked) { [DateTimeOffset]::new([DateTime]::SpecifyKind($looked, 'Utc')).ToUnixTimeSeconds() } else { $null }
            @{ names = $names; looked = $seconds } | ConvertTo-Json -Depth 4 -Compress
        }
    }
    if ($job) {
        if (Wait-Job $job -Timeout 45) { $found = Get-Safely { Receive-Job $job -ErrorAction Stop | ConvertFrom-Json } }
        Remove-Job $job -Force -ErrorAction SilentlyContinue
    }
    $updates = $null
    if ($found) {
        $names = @($found.names | Where-Object { $_ } | Sort-Object { -not $_.security }, name)
        $updates = @{
            by       = 'windows'
            looked   = $found.looked
            count    = $names.Count
            security = @($names | Where-Object { $_.security }).Count
            names    = @($names | Select-Object -First 20 | ForEach-Object { @{ name = "$($_.name)".Substring(0, [math]::Min(120, "$($_.name)".Length)); security = [bool]$_.security } })
        }
    }
    Get-Safely { @{ asked = Get-Now; updates = $updates } | ConvertTo-Json -Depth 5 | Set-Content $UpdatesFile -Encoding UTF8 } | Out-Null
    return $updates
}

# ------------------------------------------------------------------ saying only what's new
$High = 70           # a number this high...
$MovedALot = 10      # ...that has moved this much is worth saying at once
$FullEvery = 3600    # everything is sent once an hour anyway, in case something was missed
# These change all the time and never matter much, so they go along with the next message.
$CanWait = 'uptime_s', 'charge_percent', 'speed_mbps', 'errors', 'looked'

function Get-Now {
    <# The time as one number, in seconds, so times are easy to compare. #>
    return [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
}

function Get-Readings {
    <# Every reading in a report by itself: 'cpu.load_percent' = 7, 'volumes.0.mount' = 'C:'. #>
    param($Value, [string]$Name = '', [hashtable]$Into = @{})
    if ($Value -is [Management.Automation.PSCustomObject]) {
        foreach ($part in $Value.PSObject.Properties) { Get-Readings $part.Value ("$Name.$($part.Name)".TrimStart('.')) $Into | Out-Null }
    } elseif ($Value -is [array]) {
        for ($n = 0; $n -lt $Value.Count; $n++) { Get-Readings $Value[$n] "$Name.$n" $Into | Out-Null }
    } else {
        $Into[$Name] = $Value
    }
    return $Into
}

function Test-Number {
    <# True for a number. True and False count as numbers in PowerShell, and they aren't here. #>
    param($Value)
    return ($Value -is [ValueType]) -and ($Value -isnot [bool])
}

function Test-WorthSaying {
    <#
      True if something has changed that Box Beacon should hear about at once.
      Most numbers wobble all day long, and those can wait for the next sign of life, a couple of
      minutes away at most. One that's high and has moved a lot can't wait, and nor can anything
      that isn't a number: a drive's health, say.
    #>
    param([hashtable]$Before, [hashtable]$Now)
    foreach ($name in (@($Before.Keys) + @($Now.Keys) | Select-Object -Unique)) {
        $old = $Before[$name]
        $new = $Now[$name]
        if ("$old" -eq "$new" -or $CanWait -contains ($name -split '\.')[-1]) { continue }
        $oldIsNumber = Test-Number $old
        $newIsNumber = Test-Number $new
        if ($oldIsNumber -and $newIsNumber) {
            if ([math]::Max([double]$old, [double]$new) -ge $High -and [math]::Abs([double]$new - [double]$old) -ge $MovedALot) { return $true }
        } elseif (-not ($oldIsNumber -and $null -eq $new) -and -not ($newIsNumber -and $null -eq $old)) {
            return $true    # anything but a sensor that comes and goes
        }
    }
    return $false
}

function Get-Known {
    <# What Box Beacon already knows: the last report it has, its receipt for that, and when it was last spoken to. #>
    try {
        $known = Get-Content $KnownFile -Raw -ErrorAction Stop | ConvertFrom-Json
        if ($known.receipt -and $known.report -and (Test-Number $known.spoke) -and (Test-Number $known.full_at) -and (Test-Number $known.quiet)) { return $known }
    } catch { }
    return $null
}

function Get-News {
    <# What to send now: everything, only what has changed, or nothing when there's nothing worth saying yet. #>
    param($Known, [hashtable]$Report, [long]$Now)
    if (-not $Known -or $Now -lt $Known.full_at -or $Now - $Known.full_at -ge $FullEvery) { return @{ Full = $true; Message = $Report } }
    # Both go through JSON, so they are the same kind of thing and can be compared.
    $before = Get-Readings $Known.report
    $after = Get-Readings ($Report | ConvertTo-Json -Depth 6 | ConvertFrom-Json)
    $silent = $Now - $Known.spoke
    $changes = @{}
    foreach ($name in (@($before.Keys) + @($after.Keys) | Select-Object -Unique)) {
        $part = ($name -split '\.')[0]
        if ($part -ne 'uptime_s' -and "$($before[$name])" -ne "$($after[$name])") { $changes[$part] = $Report[$part] }
    }
    # Box Beacon adds up the time since start-up by itself, so that's only news after a restart.
    $restarted = (Test-Number $Report.uptime_s) -and $Report.uptime_s -lt $before['uptime_s'] + $silent - 120
    if ($restarted) { $changes['uptime_s'] = $Report.uptime_s }
    # A look takes a few seconds, so "nearly time" counts as time.
    if ($silent -ge 0 -and $silent -lt $Known.quiet - 15 -and -not $restarted -and -not (Test-WorthSaying $before $after)) { return $null }
    return @{ Full = $false; Message = @{ since = "$($Known.receipt)"; changes = $changes } }
}

function Get-AnswerCode {
    <# The number of Box Beacon's refusal, e.g. 409, or 0 if it gave no answer at all. #>
    param($ErrorRecord)
    $exception = $ErrorRecord.Exception
    while ($exception) {
        if ($exception.Response) { return [int]$exception.Response.StatusCode }
        $exception = $exception.InnerException
    }
    return 0
}

function Send-News {
    <# Tell Box Beacon what's new, or everything if it asks. Returns its answer, or nothing if there was nothing worth saying. #>
    param($Config, [hashtable]$Report)
    $now = Get-Now
    $known = Get-Known
    $news = Get-News $known $Report $now
    if (-not $news) { return $null }
    $answer = $null
    if (-not $news.Full) {
        try { $answer = Invoke-BoxBeacon -Config $Config -Path '/v1/report' -Body $news.Message }
        catch {
            # 409 means it doesn't have the report these changes belong to.
            if ((Get-AnswerCode $_) -ne 409) { throw }
        }
    }
    $fullAt = if ($known) { $known.full_at } else { $now }
    if (-not $answer -or -not $answer.receipt) {
        # An older Box Beacon gives no receipt: it wants everything, every time.
        $answer = Invoke-BoxBeacon -Config $Config -Path '/v1/report' -Body $Report
        $fullAt = $now
    }
    @{ report = $Report; receipt = "$($answer.receipt)"; spoke = $now; full_at = $fullAt; quiet = [math]::Min(3600, [int]$answer.quiet_s) } |
        ConvertTo-Json -Depth 7 -Compress | Set-Content -Path $KnownFile -Encoding UTF8
    return $answer
}

# ------------------------------------------------------------------ keeping itself up to date
# Box Beacon's answer can say that a newer version is out. All it gives is the version's number
# and the fingerprint the file must have. The file comes from the official releases, at the
# address here, so not even someone who had taken over your Box Beacon could make this PC run a
# program of their own.
$Official = 'https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags'
$TryAgainAfter = 86400

function Get-UpdateProblem {
    <# What went wrong with the last new version, for a day. After that it may be tried again. #>
    try {
        $problem = Get-Content $ProblemFile -Raw -ErrorAction Stop | ConvertFrom-Json
        $age = (Get-Now) - $problem.at
        if ($age -ge 0 -and $age -lt $TryAgainAfter -and [version]$problem.version -gt [version]$Version) {
            return @{ version = "$($problem.version)"; step = "$($problem.step)"; why = "$($problem.why)" }
        }
    } catch { }
    return $null
}

function Test-Wanted {
    <# True if what Box Beacon offers makes sense, is newer than this, and hasn't just failed here. #>
    param($Update)
    $number = '^\d{1,4}(\.\d{1,4}){2}$'
    if (-not $Update -or "$($Update.release)" -notmatch $number -or "$($Update.version)" -notmatch $number) { return $false }
    if ("$($Update.sha256)" -notmatch '^[0-9a-f]{64}$' -or [version]$Update.version -le [version]$Version) { return $false }
    $problem = Get-UpdateProblem
    return $Update.again -eq $true -or -not $problem -or $problem.version -ne $Update.version
}

function Get-OfficialAgent {
    <# Save this program, as it is in an official release, to a file. #>
    param([string]$Release, [string]$File)
    $ProgressPreference = 'SilentlyContinue'    # the progress bar makes downloads many times slower
    foreach ($letter in 'v', 'V') {             # releases have been named both ways
        try {
            Invoke-WebRequest "$Official/$letter$Release/agents/windows/boxbeacon-secure-agent.ps1" -UseBasicParsing -TimeoutSec 15 -OutFile $File
            return
        } catch {
            if ((Get-AnswerCode $_) -ne 404) { throw }
        }
    }
    throw "release $Release isn't there"
}

function Test-NewVersion {
    <# Let a new version send a report. Returns '' if that worked, or why it didn't. #>
    param([string]$File)
    $why = ''
    $until = (Get-Now) + 65    # Windows stops the whole job after two minutes
    # Twice if there's time, in case the network hiccups at just the wrong moment.
    foreach ($attempt in 1, 2) {
        $left = $until - (Get-Now)
        if ($left -lt 20) { break }
        $start = New-Object Diagnostics.ProcessStartInfo
        $start.FileName = Join-Path $PSHOME 'powershell.exe'
        $start.Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$File`""
        $start.UseShellExecute = $false
        $start.CreateNoWindow = $true
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        $process = [Diagnostics.Process]::Start($start)
        # Both are read while it runs: a program stops dead when nobody takes away what it prints.
        $printed = $process.StandardOutput.ReadToEndAsync()
        $complained = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($left * 1000)) {
            $process.Kill()
            $why = 'it never finished'
        } elseif ($process.ExitCode -eq 0) {
            return ''
        } else {
            $lines = @("$($complained.Result)`n$($printed.Result)" -split "`r?`n" | Where-Object { $_.Trim() -and $_ -notmatch '^\s*(#<|<)' })
            $why = if ($lines.Count) { $lines[0].Trim() } else { "it didn't say why" }
        }
    }
    return $why.Substring(0, [math]::Min(200, $why.Length))
}

function Update-Agent {
    <# Fetch a newer version, check it, try it, and only then put it in place of this one. #>
    param($Update)
    $new = Join-Path $InstallDir 'new-version.ps1'
    $wanted = "$($Update.version)"
    $step = 'fetch'
    try {
        try { Get-OfficialAgent -Release $Update.release -File $new }
        catch { throw "Couldn't fetch $wanted from GitHub ($($_.Exception.Message)). Check this PC can reach raw.githubusercontent.com." }
        $step = 'check'
        if ((Get-FileHash -LiteralPath $new -Algorithm SHA256).Hash -ne $Update.sha256 -or
            -not (Select-String -LiteralPath $new -SimpleMatch -Pattern "`$Version = '$wanted'" -Quiet)) {
            throw "The file on GitHub isn't the one Box Beacon expects, so it wasn't used."
        }
        $step = 'try'
        $why = Test-NewVersion $new
        if ($why) { throw "$wanted was tried and didn't work here ($why), so the old version was kept." }
        # Swapped in one move, so a power cut can't leave this PC without an agent. The old one is kept beside it.
        [IO.File]::Replace($new, $Program, (Join-Path $InstallDir 'previous-version.ps1'))
        Remove-Item $ProblemFile -ErrorAction SilentlyContinue
        Write-AgentLog "Updated from $Version to $wanted."
        Write-Output "Updated from $Version to $wanted."
    } catch {
        $problem = $_.Exception.Message
        Remove-Item $new -ErrorAction SilentlyContinue
        @{ version = $wanted; step = $step; why = $problem; at = (Get-Now) } | ConvertTo-Json | Set-Content -Path $ProblemFile -Encoding UTF8
        Write-AgentLog "Not updated: $problem"
        Write-Output "Not updated: $problem"
    }
}

# ------------------------------------------------------------------ the three jobs: install, report, uninstall
function Install-BoxBeacon {
    <# Set this PC up: key, certificate, fingerprint check, then the Scheduled Task. #>
    if (-not (Test-Administrator)) { throw 'Open PowerShell with "Run as administrator", then paste the line again.' }
    if (-not $Server -or -not $Code -or -not $Fingerprint) {
        throw 'Copy the whole line from Box Beacon Settings -> Agents: it has the address, the code and the fingerprint.'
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
    Copy-Item -LiteralPath $PSCommandPath -Destination $Program -Force
    Remove-Item $KnownFile, $ProblemFile -ErrorAction SilentlyContinue    # left by an earlier install
    @{
        ReportUrl     = $joined.report_url
        Thumbprint    = $thumbprint
        CaCertificate = $joined.ca_certificate
        Fingerprint   = $actual
        PcId          = $joined.pc_id
        Name          = $joined.name
    } | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8

    $action = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Program`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'Has a look at this PC every minute and tells Box Beacon what is new, encrypted' -Force | Out-Null

    Write-Output "Checking the encrypted connection to $($joined.report_url)..."
    try {
        $config = Get-AgentConfig
        $hello = Invoke-BoxBeacon -Config $config -Path '/v1/hello'
        $sent = Send-News -Config $config -Report (Get-HardwareReport)
        Write-Output "Done. Box Beacon knows this PC as '$($hello.name)', and its first report shows: $($sent.status)."
        Write-Output "From now on it has a look every minute, and speaks up when something changes. Its card is under Hardware -> Computers."
    } catch {
        Write-Output "Installed, but the encrypted connection didn't work yet: $(Get-ErrorDetail $_)"
        Write-Output "Check this PC can reach $($joined.report_url) (the agent port must be open on the Box Beacon machine)."
        Write-Output 'It keeps trying every minute.'
    }
}

function Send-Report {
    <#
      Have a look, and tell Box Beacon what's new. Then do the two things it may ask for: renew the
      certificate, and fetch a newer version of this agent. Problems go in agent.log.
    #>
    $config = Get-AgentConfig
    try {
        $answer = Send-News -Config $config -Report (Get-HardwareReport)
        if (-not $answer) {
            Write-Output 'Nothing new to say'
            return
        }
        Write-Output "Sent - status $($answer.status)"
        if ($answer.renew) { Update-Certificate -Config $config }
        if (Test-Wanted $answer.update) { Update-Agent $answer.update }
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
