<#
.SYNOPSIS
  Box Beacon's update helper for Windows: lets your Box Beacon decide when this PC installs its updates.

.DESCRIPTION
  What it does:
    It asks "is it my turn?" once a minute, over an encrypted connection. When it is:
      1. it takes a picture of how things are: which services are running, which
         ports are open, how much room there is;
      2. Windows installs the updates, from Microsoft, the way it always does;
      3. it restarts the PC if the updates need it;
      4. it looks again, and says whether each update really went in, whether the
         PC came back, and whether everything that was running still is.
    If somebody is using the PC, it asks them first. They can start it, or put it off.

  What it can't do:
    * It can't be given a command or a program. All Box Beacon can say is "your
      turn, for these" or "ask them", and only updates that Windows has found for
      itself count. A name that isn't on that list is ignored.
    * It holds no password, and Box Beacon has none for this PC. It has a
      certificate, and Box Beacon can't reach in: this asks, and is answered.

  While it's here, Windows doesn't install updates by itself at other times. Virus
  lists still come every day. If it hasn't heard from Box Beacon for 14 days it
  hands updates back to Windows, so a Box Beacon that's gone can never leave a PC
  without them.

  The switches, all but the last for an administrator:
    -Install    say yes (use the line from Box Beacon)
    -Show       what would be sent, without sending it
    -Uninstall  take it back: Windows looks after its own updates again
    -Apply      installs one turn's updates. A task uses this
    -Question   puts the question on the screen, as the person who's signed in. A task uses this
    (none)      one go, every minute. A task uses this

  What uses it: the Scheduled Task "Box Beacon Update Helper", as SYSTEM.
  app/update_controller.py decides what it's told.

  What it needs: Windows 10 or 11, or Windows Server 2016 or later, with the
  built-in Windows PowerShell 5.1. Nothing to download, apart from newer versions
  of this file, and those only from Box Beacon's official releases.
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [string]$Server,
    [string]$Code,
    [string]$Fingerprint,
    [switch]$Show,
    [switch]$Uninstall,
    [switch]$Apply,
    [switch]$Question
)

$ErrorActionPreference = 'Stop'
$Version = '1.0.0'
$TaskName = 'Box Beacon Update Helper'                     # every minute
$InstallTask = 'Box Beacon Update Helper - Install'        # one turn's updates
$QuestionTask = 'Box Beacon Update Helper - Question'      # the question on the screen
# In Program Files, where only administrators can change anything. Everybody can read it, and there's nothing secret in it.
$InstallDir = Join-Path $env:ProgramFiles 'Box Beacon Update Helper'
$Program = Join-Path $InstallDir 'boxbeacon-updates.ps1'
$ConfigFile = Join-Path $InstallDir 'config.json'
$StateFile = Join-Path $InstallDir 'state.json'              # where it's got to. It has to know after a restart
$AppliedFile = Join-Path $InstallDir 'applied.json'          # how the installing ended
$QuestionFile = Join-Path $InstallDir 'question.json'        # what to ask on the screen
$BeforeFile = Join-Path $InstallDir 'before.json'            # how Windows' own updates were set
$ProblemFile = Join-Path $InstallDir 'update-problem.json'   # why the last new version of this didn't work
$LogFile = Join-Path $InstallDir 'agent.log'
$OwnUpdates = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate'
$LookEvery = 3600           # how often Windows is asked to look for updates
$AloneFor = 14 * 86400      # without a word from Box Beacon for this long, the PC updates itself again
$Settle = 180               # after a restart, how long things are given to start
$GiveUp = 900               # and how long before one that hasn't started counts as a problem
$Started, $Later = 10, 20   # what the question's task ends with when a button is pressed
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

function Get-Safely {
    <# One reading, or nothing when Windows won't give it on this PC. That mustn't cost the rest of the report. #>
    param([scriptblock]$Read)
    try { & $Read } catch { }
}

function Get-Now {
    <# The time as one number, in seconds, so times are easy to compare. #>
    return [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
}

function Read-Kept {
    <# One of this program's own files as a table, or an empty one if it isn't there or can't be read. #>
    param([string]$File)
    $table = @{}
    $kept = Get-Safely { Get-Content -LiteralPath $File -Raw -ErrorAction Stop | ConvertFrom-Json }
    if ($kept -is [Management.Automation.PSCustomObject]) { foreach ($one in $kept.PSObject.Properties) { $table[$one.Name] = $one.Value } }
    return $table
}

function Save-Kept {
    <# Write one of them in one move, so a power cut can't leave half of it. #>
    param([string]$File, $Value)
    $new = "$File.new"
    [IO.File]::WriteAllText($new, ($Value | ConvertTo-Json -Depth 8 -Compress))
    if (Test-Path -LiteralPath $File) { [IO.File]::Replace($new, $File, [NullString]::Value) } else { [IO.File]::Move($new, $File) }
}

$Secret = '(?i)((?:pass(?:word|wd|phrase)?|secret|token|api[-_ ]?key|authorization|bearer)["'']?\s*[:=\s]\s*["'']?(?:(?:bearer|basic)\s+)?)[^\s"'',;]{3,}'

function Format-Line {
    <# A log entry on one line, without anything that looks like a password, and never too long. #>
    param([string]$Text)
    $line = (($Text -replace '\s+', ' ') -replace '[\x00-\x1f\x7f]', '' -replace $Secret, '$1(taken out)').Trim()
    return $line.Substring(0, [math]::Min(300, $line.Length))
}

function Format-Names {
    <# "spooler, w32time" and at most three more. #>
    param($Names)
    return (@($Names | Select-Object -First 5) -join ', ')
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
Subject = "CN=Box Beacon updates"
KeyAlgorithm = RSA
KeyLength = 2048
Exportable = FALSE
MachineKeySet = TRUE
ProviderName = "$provider"
RequestType = PKCS10
HashAlgorithm = sha256
KeyUsage = 0x80
FriendlyName = "Box Beacon updates"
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
            throw "Windows could not store the certificate Box Beacon signed ($why). The key made for it was not found. Make a new line in Box Beacon, under Update controller, Machines, and run that one."
        }
        try {
            $key = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($pending)
            $withKey = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::CopyWithPrivateKey($signed, $key)
            $store = New-Object Security.Cryptography.X509Certificates.X509Store('My', 'LocalMachine')
            $store.Open('ReadWrite')
            try { $store.Add($withKey) } finally { $store.Close() }
        } catch {
            throw "Windows could not store the certificate Box Beacon signed ($why; then: $($_.Exception.Message)). Make a new line in Box Beacon, under Update controller, Machines, and run that one."
        }
        # The placeholder is no longer needed. Its key now belongs to the stored certificate, so keep the key.
        Remove-Item $pending.PSPath -ErrorAction SilentlyContinue
        $installed = Get-Item "Cert:\LocalMachine\My\$($signed.Thumbprint)" -ErrorAction SilentlyContinue
    }
    if (-not $installed -or -not $installed.HasPrivateKey) {
        throw 'Windows stored the certificate but not with its key. Make a new line in Box Beacon, under Update controller, Machines, and run that one.'
    }

    # Tidy up: placeholders left by earlier attempts that never finished, with their keys.
    # Never the one for the key just used.
    Get-ChildItem Cert:\LocalMachine\REQUEST -ErrorAction SilentlyContinue |
        Where-Object { $_.Subject -eq 'CN=Box Beacon updates' -and -not (& $sameKey $_) } |
        ForEach-Object { Remove-Item $_.PSPath -DeleteKey -ErrorAction SilentlyContinue }
    return $signed.Thumbprint
}

# ------------------------------------------------------------------ talking to Box Beacon
function Get-AgentConfig {
    <# The settings saved at install: where to report, this PC's certificate, and Box Beacon's fingerprint. #>
    if (-not (Test-Path $ConfigFile)) { throw 'This PC is not set up yet. Run the line from Box Beacon, under Update controller, Machines.' }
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
    if (-not $mine) { throw "This PC's Box Beacon certificate is missing. Make a new line in Box Beacon, under Update controller, Machines, and run that one." }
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

# ------------------------------------------------------------------ what Windows has found
# Left out: virus lists, which come every day and look after themselves, and a new version of Windows itself, which isn't an update.
$LeaveOut = 'e0789628-ce08-4437-be74-2495b842f43b', '3689bdc8-b205-4af4-8d4a-a63924c5e9d5'
$Security = '0fa1201d-4330-4fa8-8ae9-b877473b6441'

function ConvertTo-Waiting {
    <# One update as Windows describes it, as what's sent. Nothing if it isn't one that Box Beacon looks after. #>
    param($Update)
    $kinds = @($Update.Categories | ForEach-Object { $_.CategoryID })
    # The optional ones are for people who ask for them, and one that only wants a restart is already in.
    if ($Update.BrowseOnly -or $Update.RebootRequired -or @($kinds | Where-Object { $LeaveOut -contains $_ }).Count) { return $null }
    $title = "$($Update.Title)".Trim()
    return @{
        name     = $title.Substring(0, [math]::Min(120, $title.Length))
        new      = "$($Update.Identity.UpdateID).$($Update.Identity.RevisionNumber)"
        security = [bool]($Update.MsrcSeverity -or $kinds -contains $Security)
        restart  = $Update.InstallationBehavior.RebootBehavior -ne 0
    }
}

function Get-Found {
    <# Everything Windows is offering now. With -Online it asks Microsoft; without, it's what Windows already knows. #>
    param([switch]$Online, [string]$Which = 'IsInstalled=0 and IsHidden=0')
    $session = New-Object -ComObject Microsoft.Update.Session
    $session.ClientApplicationID = 'Box Beacon'
    $searcher = $session.CreateUpdateSearcher()
    $searcher.Online = [bool]$Online
    return @{ Session = $session; Updates = @($searcher.Search($Which).Updates) }
}

function Get-Waiting {
    <# The updates this PC is missing, the ones for security first. #>
    param($Updates)
    $all = @($Updates | ForEach-Object { ConvertTo-Waiting $_ } | Where-Object { $_ })
    return @($all | Sort-Object { -not $_.security }, { $_.name })
}

function Test-RestartWanted {
    <# Whether something that's been installed is waiting for a restart. #>
    if (Get-Safely { (New-Object -ComObject Microsoft.Update.SystemInfo).RebootRequired }) { return $true }
    return Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'
}

function Get-Boot {
    <# When this PC last started. A new one means that it has restarted. #>
    return "$(Get-Safely { [DateTimeOffset]::new((Get-CimInstance Win32_OperatingSystem).LastBootUpTime).ToUnixTimeSeconds() })"
}

function Get-Build {
    <# Which build of Windows is running, "26200.7462". The big monthly update always raises it. #>
    $v = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    return "$($v.CurrentBuild).$($v.UBR)"
}

# ------------------------------------------------------------------ before and after
# These come and go by themselves, whatever Windows says about when they start.
$ComeAndGo = 'sppsvc', 'edgeupdate', 'edgeupdatem', 'gupdate', 'gupdatem', 'MapsBroker', 'TrustedInstaller', 'wuauserv', 'BITS', 'UsoSvc', 'WaaSMedicSvc', 'DoSvc', 'InstallService', 'RemoteRegistry', 'WbioSrvc'

function Get-Picture {
    <# How things are now, to compare with afterwards. Only what ought to be the same. #>
    $services = @(Get-CimInstance Win32_Service -Filter "StartMode='Auto'" | Where-Object {
        # Services that start with the PC and stay. One that starts when something happens isn't news when it stops,
        # and those that end in _4f2a1 belong to whoever is signed in: they have another name every time.
        $ComeAndGo -notcontains $_.Name -and $_.Name -notmatch '^(GoogleUpdater|clr_optimization)|_[0-9a-f]{4,8}$' -and
        -not (Test-Path "HKLM:\SYSTEM\CurrentControlSet\Services\$($_.Name)\TriggerInfo") })
    # Only those of the PC's own services (session 0). Somebody's music player opens one too, and it's gone until they sign in again.
    $own = @(Get-Process | Where-Object { $_.SessionId -eq 0 } | ForEach-Object { $_.Id })
    $ports = @(Get-Safely { Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object { $own -contains $_.OwningProcess -and $_.LocalPort -lt 49152 -and $_.LocalAddress -notmatch '^(127\.|::1$)' } | ForEach-Object { [int]$_.LocalPort } } | Sort-Object -Unique)
    $broken = @(Get-Safely { Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode<>0 and ConfigManagerErrorCode<>22 and ConfigManagerErrorCode<>45' | ForEach-Object { "$($_.Name)" } } | Where-Object { $_ } | Sort-Object -Unique)
    return @{
        services = @($services | Where-Object { $_.State -eq 'Running' } | ForEach-Object { "$($_.DisplayName)" } | Sort-Object)
        doors    = $ports
        broken   = $broken
        free     = [int64](Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$env:SystemDrive'").FreeSpace
        build    = Get-Build
        boot     = Get-Boot
    }
}

function Test-WentIn {
    <# 1. Did it go in? Windows' own list of what's installed, looked at afresh, and never what the installer said. #>
    param($Turn, $Applied, [string]$BuildBefore, [string]$BuildNow, [scriptblock]$IsInstalled)
    $items = @()
    foreach ($update in @($Turn.updates | Where-Object { $_ })) {
        $there = [bool](& $IsInstalled "$($update.new)")
        $said = @($Applied.results | Where-Object { $_ -and $_.new -eq $update.new }) | Select-Object -First 1
        $after = if ($there) { 'Installed' } elseif ($said -and $said.code) { "Not installed: $($said.code)" } else { 'Not installed' }
        # The big one has its build number in its name. "Installed" isn't true until that's what is running.
        if ($there -and $update.name -match '\((\d{5}\.\d+)\)\s*$' -and $BuildNow -and [version]$BuildNow -lt [version]$Matches[1]) {
            $there = $false
            $after = "Windows says installed, but it's still running $BuildNow"
        }
        $items += @{ name = $update.name; before = 'Not installed'; wanted = 'Installed'; after = $after; ok = $there }
    }
    $gone = @($Turn.gone | Where-Object { $_ })
    $also = if ($gone.Count) { "$($gone.Count) $(if ($gone.Count -eq 1) { "wasn't" } else { "weren't" }) offered any more by the time its turn came" } else { '' }
    $missing = @($items | Where-Object { -not $_.ok })
    $items += @($gone | ForEach-Object { @{ name = "$_"; before = 'Not installed'; wanted = ''; after = 'Not offered any more'; ok = $true } })
    if (-not @($Turn.updates | Where-Object { $_ }).Count) { return @{ ok = $true; why = "Nothing went in. $(if ($also) { $also } else { 'It only had to restart' })"; items = $items } }
    if ($missing.Count) { return @{ ok = $false; why = "$($missing.Count) of $($items.Count - $gone.Count) didn't go in: $((@($missing | Select-Object -First 3 | ForEach-Object { $_.name })) -join ', ')"; items = $items } }
    $many = $items.Count - $gone.Count
    $why = if ($many -eq 1) { 'It is in' } else { "All $many are in" }
    if ($also) { $why += ". $also" }
    if ($BuildBefore -and $BuildNow -ne $BuildBefore) { $why += ", and Windows went from build $BuildBefore to $BuildNow" }
    return @{ ok = $true; why = $why; items = $items }
}

function Test-CameBack {
    <# 2. Did it come back? If it didn't need to restart, it never went away. #>
    param($State, [string]$Boot, [bool]$StillWants)
    if (-not $State.restarted_at) {
        return @{ ok = $true; why = $(if ($State.restart_left) { "It still has to restart. There wasn't time" } else { "It didn't need to restart" }) }
    }
    $times = @{ restarted_at = $State.restarted_at; back_at = $State.back_at }
    if ($State.before.boot -eq $Boot) { return $times + @{ ok = $false; why = "It was told to restart, and it didn't" } }
    if ($StillWants) { return $times + @{ ok = $false; why = 'It restarted, but it still wants to restart' } }
    return $times + @{ ok = $true; why = 'It restarted' }
}

function Test-StillWell {
    <# 3. Is it still well? What was running before, and isn't now. #>
    param($Before, $After)
    $compare = @(); $wrong = @()
    foreach ($kind in @(@('services', 'Services running', 'service', 'running'), @('doors', 'Ports open', 'port', 'open'))) {
        $was = @($Before.($kind[0]) | Where-Object { $_ }); $is = @($After.($kind[0]) | Where-Object { $_ })
        $gone = @($was | Where-Object { $is -notcontains $_ })
        $compare += @{ what = $kind[1]; before = "$($was.Count)"; after = "$($is.Count)" + $(if ($gone.Count) { ", without $(Format-Names $gone)" }); ok = -not $gone.Count }
        if ($gone.Count -eq 1) { $wrong += "A $($kind[2]) that was $($kind[3]) isn't now: $($gone[0])" }
        elseif ($gone.Count) { $wrong += "$($gone.Count) $($kind[2])s that were $($kind[3]) aren't now: $(Format-Names $gone)" }
    }
    $new = @(@($After.broken) | Where-Object { $_ -and @($Before.broken) -notcontains $_ })
    $compare += @{ what = 'Hardware with a problem'; before = "$(@($Before.broken | Where-Object { $_ }).Count)"; after = "$(@($After.broken | Where-Object { $_ }).Count)" + $(if ($new.Count) { ", with $(Format-Names $new)" }); ok = -not $new.Count }
    if ($new.Count) { $wrong += "Windows has a problem with $(Format-Names $new)" }
    $low = $After.free -le 5e8
    $compare += @{ what = 'Free space'; before = ('{0:N1} GB' -f ($Before.free / 1e9)); after = ('{0:N1} GB' -f ($After.free / 1e9)); ok = -not $low }
    if ($low) { $wrong += 'Only {0:N0} MB of space is left' -f ($After.free / 1e6) }
    $compare += @{ what = 'Build of Windows'; before = "$($Before.build)"; after = "$($After.build)"; ok = $true }
    return @{ ok = -not $wrong.Count; why = $(if ($wrong.Count) { $wrong -join '. ' } else { 'Everything that was running still is' }); compare = $compare }
}

function Get-LogEntries {
    <# What Windows wrote down since the turn began: about the updates, about restarts, and anything that went wrong. #>
    param([long]$Since)
    $from = [DateTimeOffset]::FromUnixTimeSeconds($Since).LocalDateTime
    $wanted = @(
        @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-WindowsUpdateClient'; Id = 19, 20, 43, 44; StartTime = $from }
        @{ LogName = 'System'; ProviderName = 'User32'; Id = 1074; StartTime = $from }
        @{ LogName = 'Setup'; StartTime = $from }
        @{ LogName = 'System'; Level = 1, 2; StartTime = $from }
        @{ LogName = 'Application'; Level = 1, 2; StartTime = $from }
    )
    $seen = @{}; $lines = @()
    foreach ($filter in $wanted) {
        foreach ($event in @(Get-Safely { Get-WinEvent -FilterHashtable $filter -MaxEvents 40 -ErrorAction Stop })) {
            if (-not $event -or $seen["$($event.LogName)$($event.RecordId)"]) { continue }
            $seen["$($event.LogName)$($event.RecordId)"] = $true
            $lines += @{ at = [DateTimeOffset]::new($event.TimeCreated).ToUnixTimeSeconds(); from = "$($event.ProviderName)" -replace '^Microsoft-Windows-', ''; text = (Format-Line "$($event.Message)"); bad = [bool]($event.Id -eq 20 -or $event.Level -in 1, 2) }
        }
    }
    $bad = @($lines | Where-Object { $_.bad } | Sort-Object { $_.at } | Select-Object -Last 60)
    return @($bad + @($lines | Where-Object { -not $_.bad } | Sort-Object { $_.at } | Select-Object -Last 40))
}

# ------------------------------------------------------------------ one turn, a step at a time
function Start-Turn {
    <# Its turn has come. Only updates that Windows found for itself count, whatever Box Beacon named. #>
    param([hashtable]$State, $Turn, $Found)
    $wanted = @(); $gone = @()
    foreach ($one in @($Turn.updates | Where-Object { $_ })) {
        $mine = @(@($Found) | Where-Object { $_ -and $_.name -eq "$($one.name)" })
        if ($mine.Count) { $wanted += $mine } else { $gone += Format-Line "$($one.name)" }    # it went in some other way, or a newer one has taken its place
    }
    foreach ($old in 'restarted_at', 'back_at', 'applied', 'result', 'restart_left', 'asked', 'said') { $State.Remove($old) }
    $State.turn = @{ id = "$($Turn.id)".Substring(0, [math]::Min(60, "$($Turn.id)".Length)); updates = $wanted; gone = $gone; restart_by = [double]$Turn.restart_by }
    $State.stage = 'installing'
    $State.before = Get-Picture
    $State.installing_at = Get-Now
    Remove-Item -LiteralPath $AppliedFile -ErrorAction SilentlyContinue
    Save-Kept $StateFile $State
    Start-ScheduledTask -TaskName $InstallTask
}

function Install-Turn {
    <# Have Windows download and install this turn's updates. How each one ended goes in applied.json. #>
    $state = Read-Kept $StateFile
    $wanted = @($state.turn.updates | ForEach-Object { "$($_.new)" })
    $results = @(); $restart = $false; $problem = ''
    try {
        if ($wanted.Count) {
            $found = Get-Found -Online
            $mine = @($found.Updates | Where-Object { $wanted -contains "$($_.Identity.UpdateID).$($_.Identity.RevisionNumber)" })
            foreach ($update in $mine) { if (-not $update.EulaAccepted) { $update.AcceptEula() } }
            # Some have to go in by themselves (Impact 2). They go first, because the others may need them.
            $alone = @($mine | Where-Object { $_.InstallationBehavior.Impact -eq 2 })
            $sets = @($alone | ForEach-Object { , @($_) }) + , @($mine | Where-Object { $_.InstallationBehavior.Impact -ne 2 })
            foreach ($set in @($sets | Where-Object { $_.Count })) {
                $these = New-Object -ComObject Microsoft.Update.UpdateColl
                foreach ($update in $set) { [void]$these.Add($update) }
                $downloader = $found.Session.CreateUpdateDownloader()
                $downloader.Updates = $these
                $fetched = $downloader.Download()
                $installer = $found.Session.CreateUpdateInstaller()
                $installer.Updates = $these
                $done = $installer.Install()
                $restart = $restart -or $done.RebootRequired
                for ($n = 0; $n -lt $these.Count; $n++) {
                    $one = $done.GetUpdateResult($n)
                    $number = if ($one.HResult) { $one.HResult } else { $fetched.GetUpdateResult($n).HResult }
                    $good = $one.ResultCode -in 2, 3    # succeeded, or succeeded with something to say
                    $id = $these.Item($n).Identity
                    $results += @{ new = "$($id.UpdateID).$($id.RevisionNumber)"; name = "$($these.Item($n).Title)"; ok = $good; code = $(if ($good) { '' } else { '0x{0:x8}' -f $number }) }
                }
            }
        }
    } catch {
        $number = $_.Exception.HResult
        if ($_.Exception.InnerException) { $number = $_.Exception.InnerException.HResult }
        $problem = '0x{0:x8} {1}' -f $number, (Format-Line $_.Exception.Message)
    }
    Save-Kept $AppliedFile @{ results = $results; restart = $restart; problem = $problem; ended = Get-Now }
}

function Test-Installing {
    <# Whether the installing is still going on. #>
    return "$((Get-ScheduledTask -TaskName $InstallTask -ErrorAction SilentlyContinue).State)" -in 'Running', 'Queued'
}

function Step-Turn {
    <# Take the turn one step further, if it's ready for one. #>
    param([hashtable]$State, [long]$Now)
    if ($State.stage -eq 'installing') {
        if ($Now - $State.installing_at -lt 30 -or (Test-Installing)) { return }
        $applied = Read-Kept $AppliedFile
        if (-not $applied.ended) { $applied = @{ results = @(); restart = $false; problem = ''; ended = $Now; cut = $true } }    # it was cut off, by a power cut perhaps
        $State.applied = $applied
        $failed = @($applied.results | Where-Object { $_ -and -not $_.ok }).Count -or $applied.problem -or $applied.cut
        $wants = $applied.restart -or (Test-RestartWanted)
        # Windows can only finish some of them while it starts, so it restarts even if one of the others failed.
        if ($wants -and -not $applied.cut -and $Now -lt $State.turn.restart_by) {
            $State.stage = 'restarting'
            $State.restarted_at = $Now
            Save-Kept $StateFile $State
            Restart-ThisPc
            return
        }
        $State.stage = 'checking'
        $State.back_at = $Now
        $State.restart_left = [bool]($wants -and -not $failed)
    } elseif ($State.stage -eq 'restarting') {
        if ($State.before.boot -eq (Get-Boot) -and $Now - $State.restarted_at -lt 900) { return }    # it's on its way down
        $State.stage = 'checking'
        $State.back_at = $Now
    } elseif ($State.stage -eq 'checking' -and (-not $State.restarted_at -or $Now - $State.back_at -ge $Settle)) {
        $result = Get-Result $State $Now
        # Some services take their time after a restart, so it's only "no" if it still is after a quarter of an hour.
        if (-not $result.checks.well.ok -and $State.restarted_at -and $Now - $State.back_at -lt $GiveUp) { return }
        $State.result = $result
        $State.stage = 'done'
    }
    Save-Kept $StateFile $State
}

function Restart-ThisPc {
    <# Restart in a minute, saying why, so that Windows' own log has it too. #>
    & shutdown.exe /r /t 60 /d p:2:17 /c 'Box Beacon: updates have gone in, and this PC has to restart to finish them.' | Out-Null
}

function Get-Result {
    <# The three checks and the log entries: everything Box Beacon needs to say whether it worked, and why not. #>
    param([hashtable]$State, [long]$Now)
    $after = Get-Picture
    $isInstalled = { param([string]$Id) Test-InstalledUpdate $Id }
    $code = "$(@($State.applied.results | Where-Object { $_ -and -not $_.ok } | ForEach-Object { $_.code }) | Select-Object -First 1)"
    if (-not $code -and $State.applied.problem) { $code = "$($State.applied.problem)".Split(' ')[0] }
    $whole = @($State.applied.results | Where-Object { $_ } | ForEach-Object { "$(if ($_.ok) { 'Installed' } else { "Failed with $($_.code)" }): $($_.name)" }) + @("$($State.applied.problem)" | Where-Object { $_ })
    return @{
        turn = $State.turn.id; started = $State.installing_at; ended = $Now; code = $(if ($State.applied.cut) { -1 } elseif ($code) { $code } else { 0 })
        log = @(Get-LogEntries $State.installing_at); whole = ($whole -join "`n"); restart_left = [bool]$State.restart_left
        checks = @{
            in   = Test-WentIn $State.turn $State.applied "$($State.before.build)" $after.build $isInstalled
            back = Test-CameBack $State $after.boot (Test-RestartWanted)
            well = Test-StillWell $State.before $after
        }
    }
}

function Test-InstalledUpdate {
    <# Whether Windows has an update in its list of what's installed. #>
    param([string]$Id)
    $name = $Id.Substring(0, [math]::Max(0, $Id.LastIndexOf('.')))
    if ($name -notmatch '^[0-9a-fA-F-]{36}$') { return $false }
    $found = @((Get-Found -Which "UpdateID='$name' and IsInstalled=1").Updates)
    if ($found.Count) { return $true }
    # A newer one can take its place in the list at once. Then the history says how it went.
    $searcher = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher()
    $many = $searcher.GetTotalHistoryCount()
    if (-not $many) { return $false }
    $last = @($searcher.QueryHistory(0, [math]::Min($many, 100)) | Where-Object { $_.UpdateIdentity.UpdateID -eq $name -and $_.Operation -eq 1 }) | Select-Object -First 1
    $offered = @((Get-Found -Which "UpdateID='$name' and IsInstalled=0").Updates).Count
    return [bool]($last -and $last.ResultCode -in 2, 3 -and -not $offered)
}

# ------------------------------------------------------------------ Windows' own updates
function Get-WhoElse {
    <# Who already looks after this PC's updates, or '' if nobody does. Box Beacon leaves those alone. #>
    $theirs = Get-Safely { Get-ItemProperty $OwnUpdates -ErrorAction Stop }
    if ($theirs.WUServer) { return "a company's update server" }
    $inTune = Get-Safely { Get-Item 'HKLM:\SOFTWARE\Microsoft\PolicyManager\current\device\Update' -ErrorAction Stop }
    if ($inTune -and @($inTune.GetValueNames() | Where-Object { $_ -notmatch '_(ProviderSet|WinningProvider)$|^$' }).Count) { return "a company's own rules (Intune, or something like it)" }
    foreach ($rule in 'DeferQualityUpdates', 'DeferQualityUpdatesPeriodInDays', 'TargetReleaseVersion') { if ($null -ne $theirs.$rule) { return "a company's own rules" } }
    return ''
}

function Set-NotByItself {
    <# Windows installs nothing by itself from now on. How it was set before is kept. #>
    $key = "$OwnUpdates\AU"
    if ((Read-Kept $BeforeFile).ContainsKey('NoAutoUpdate')) { if ((Get-Safely { (Get-ItemProperty $key).NoAutoUpdate }) -eq 1) { return } }
    else { Save-Kept $BeforeFile @{ NoAutoUpdate = Get-Safely { (Get-ItemProperty $key -ErrorAction Stop).NoAutoUpdate } } }
    New-Item $key -Force -ErrorAction SilentlyContinue | Out-Null
    New-ItemProperty $key -Name NoAutoUpdate -Value 1 -PropertyType DWord -Force | Out-Null
}

function Restore-OwnUpdates {
    <# Windows looks after its own updates again, the way it did before. #>
    if (-not (Test-Path -LiteralPath $BeforeFile)) { return }
    $before = (Read-Kept $BeforeFile).NoAutoUpdate
    $key = "$OwnUpdates\AU"
    if ($null -ne $before) { Get-Safely { Set-ItemProperty $key -Name NoAutoUpdate -Value ([int]$before) -Type DWord } }
    else { Get-Safely { Remove-ItemProperty $key -Name NoAutoUpdate -ErrorAction Stop } }
    Remove-Item -LiteralPath $BeforeFile -ErrorAction SilentlyContinue
}

function Update-VirusList {
    <# Windows' own virus checker gets its list twice a day, whatever happens to the other updates. #>
    param([hashtable]$State, [long]$Now)
    if ($Now - [long]$State.virus_at -lt 43200) { return }
    $State.virus_at = $Now
    $job = Get-Safely { Start-Job -ScriptBlock { if ((Get-MpComputerStatus).AMServiceEnabled) { Update-MpSignature } } }
    if ($job) { [void](Wait-Job $job -Timeout 300); Remove-Job $job -Force -ErrorAction SilentlyContinue }
}

# ------------------------------------------------------------------ asking whoever is using it
function Get-Desk {
    <# The session of whoever is signed in, or $null if nobody is. Everybody who's signed in has a desktop, and that's a program called explorer. #>
    $desk = Get-Safely { Get-Process explorer -ErrorAction Stop | Where-Object { $_.SessionId -gt 0 } | Sort-Object StartTime -Descending | Select-Object -First 1 }
    if ($desk) { return $desk.SessionId }
    return $null
}

function Show-Question {
    <# Put a question on the screen, once. The answer is the number the task ends with, so nobody needs to be able to write anywhere. #>
    param([hashtable]$State, $Ask, $Desk)
    if ($null -eq $Desk -or $State.asked -eq "$($Ask.id)") { return }
    Stop-ScheduledTask -TaskName $QuestionTask -ErrorAction SilentlyContinue
    # Only numbers and one of three words come from Box Beacon. What's said is written here.
    $kind = if ("$($Ask.kind)" -in 'now', 'waiting', 'must') { "$($Ask.kind)" } else { return }
    Save-Kept $QuestionFile @{ kind = $kind; by = [double]$Ask.by; left = [int]$Ask.left; used = [int]$Ask.used; hours = [int]$Ask.hours; count = [int]$Ask.count; restart = [bool]$Ask.restart }
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    [void]$service.GetFolder('\').GetTask($QuestionTask).RunEx($null, 4, [int]$Desk, $null)    # 4 = in this session
    $State.asked = "$($Ask.id)"
    $State.asked_at = Get-Now
    $State.Remove('said')
}

function Read-Answer {
    <# What the person pressed, if they have. #>
    param([hashtable]$State)
    if (-not $State.asked -or $State.said) { return }
    $task = Get-ScheduledTask -TaskName $QuestionTask -ErrorAction SilentlyContinue
    if (-not $task -or "$($task.State)" -in 'Running', 'Queued') { return }
    $last = $task | Get-ScheduledTaskInfo
    # If it never came up, this is still the answer to the question before.
    if (-not $last.LastRunTime -or [DateTimeOffset]::new($last.LastRunTime).ToUnixTimeSeconds() -lt [long]$State.asked_at - 5) { return }
    $ended = $last.LastTaskResult
    $answer = if ($ended -eq $Started) { 'start' } elseif ($ended -eq $Later) { 'later' } else { return }
    $State.said = @{ id = $State.asked; answer = $answer }
}

function Get-Words {
    <# What the question says. All of it is written here, from the few numbers Box Beacon sent. #>
    param([hashtable]$Q, [datetime]$Now)
    $by = if ($Q.by) { [DateTimeOffset]::FromUnixTimeSeconds([long]$Q.by).LocalDateTime } else { $null }
    $time = if ($by) { $by.ToString('HH:mm') }
    $day = if (-not $by -or $by.Date -eq $Now.Date) { 'tonight' } elseif ($by.Date -eq $Now.Date.AddDays(1)) { 'tomorrow evening' } else { "on $($by.DayOfWeek) evening" }
    $what = $(if ($Q.count -eq 1) { '1 update' } elseif ($Q.count) { "$($Q.count) updates" })
    $what = if ($Q.restart -and $what) { "$what and a restart" } elseif ($Q.restart) { 'A restart' } else { $what }
    $off = if ($Q.used -eq 1) { "You've put it off once. " } elseif ($Q.used) { "You've put it off $($Q.used) times. " } else { '' }
    $more = if ($Q.used) { $(if ($Q.left -eq 1) { 'You can do it once more.' } else { "You can do it $($Q.left) more times." }) } elseif ($Q.left -eq 1) { 'You can put it off once.' } else { "You can put it off $($Q.left) times." }
    if ($Q.kind -eq 'must') {
        $away = if ($by) { [math]::Max(1, [math]::Round(($by - $Now).TotalMinutes)) } else { 10 }
        $how = if ($away -ge 120) { "$([math]::Floor($away / 60)) hours" + $(if ($away % 60) { " $($away % 60) minutes" }) } elseif ($away -ge 60) { '1 hour' + $(if ($away % 60) { " $($away % 60) minutes" }) } elseif ($away -eq 1) { '1 minute' } else { "$away minutes" }
        return @{ urgent = $true; title = $(if ($away -le 60) { 'This PC is about to restart' } else { 'This PC has to restart today' }); lines = @("It starts its updates at $time. That's in $how."; 'Save your work, and leave it switched on.'); go = 'Start now'; wait = 'OK'; small = $(if ($away -gt 60) { 'It tells you again an hour before, and 10 minutes before.' } else { '' }) }
    }
    if ($Q.kind -eq 'now') {
        return @{ urgent = $false; title = 'Updates are ready to go in'; lines = @("$what. It can take half an hour or more."; "Save your work. If you don't press anything, it starts at $time."); go = 'Start now'; wait = "Not for $($Q.hours) hours"; small = "$off$more" }
    }
    return @{ urgent = $false; title = $(if ($Q.used) { 'Updates are still waiting' } else { 'Updates are waiting' }); lines = @("$what. It can take half an hour or more."; $(if ($by) { "Leave this PC on $day, and it does them by itself at $time." } else { 'Leave this PC on this evening, and it does them by itself.' })); go = 'Start now'; wait = "Not for $($Q.hours) hours"; small = "$off$more" }
}

function Show-Window {
    <# The question itself, on the screen of whoever is signed in. Ends with the number of the button. #>
    $q = Read-Kept $QuestionFile
    if (-not $q.kind) { exit 0 }
    $words = Get-Words $q (Get-Date)
    Add-Type -AssemblyName PresentationFramework
    [xml]$look = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Title="Box Beacon" Width="440" SizeToContent="Height" ResizeMode="NoResize"
        WindowStartupLocation="CenterScreen" Topmost="True" ShowActivated="False" Background="#FFFFFF" FontFamily="Segoe UI" FontSize="15" Foreground="#14202F">
  <StackPanel>
    <Border Height="5" Background="$(if ($words.urgent) { '#DC3C3D' } else { '#F5B400' })"/>
    <StackPanel Margin="22,16,22,20">
      <TextBlock Text="Box Beacon" FontSize="13" Foreground="#56627A"/>
      <TextBlock x:Name="Heading" FontSize="21" FontWeight="SemiBold" TextWrapping="Wrap" Margin="0,6,0,0"/>
      <TextBlock x:Name="First" TextWrapping="Wrap" Margin="0,12,0,0"/>
      <TextBlock x:Name="Second" TextWrapping="Wrap" Margin="0,8,0,0"/>
      <Grid Margin="0,18,0,0"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions>
        <Button x:Name="Go" Grid.Column="0" Height="46" FontWeight="SemiBold" Background="#14202F" Foreground="#FFFFFF" BorderBrush="#14202F"/>
        <Button x:Name="Wait" Grid.Column="2" Height="46" FontWeight="SemiBold" Background="#FFFFFF" Foreground="#14202F" BorderBrush="#C3CCD8"/></Grid>
      <TextBlock x:Name="Small" FontSize="13" Foreground="#56627A" TextWrapping="Wrap" Margin="0,12,0,0"/>
    </StackPanel>
  </StackPanel>
</Window>
"@
    $window = [Windows.Markup.XamlReader]::Load((New-Object Xml.XmlNodeReader $look))
    $window.FindName('Heading').Text = $words.title
    $window.FindName('First').Text = $words.lines[0]
    $window.FindName('Second').Text = $words.lines[1]
    $window.FindName('Go').Content = $words.go
    $window.FindName('Wait').Content = $words.wait
    $window.FindName('Small').Text = $words.small
    $script:pressed = 0
    # Nothing is chosen to begin with, and it doesn't take the keyboard, so somebody who's typing can't start it by mistake.
    $window.FindName('Go').Add_Click({ $script:pressed = $Started; $window.Close() })
    $window.FindName('Wait').Add_Click({ $script:pressed = $(if ($q.kind -eq 'must') { 0 } else { $Later }); $window.Close() })
    if ($q.by -and $q.kind -ne 'waiting') {
        $clock = New-Object Windows.Threading.DispatcherTimer
        $clock.Interval = [TimeSpan]::FromSeconds([math]::Max(5, $q.by - (Get-Now)))
        $clock.Add_Tick({ $window.Close() })
        $clock.Start()
    }
    [void]$window.ShowDialog()
    exit $script:pressed
}

# ------------------------------------------------------------------ once a minute
function Get-Message {
    <# Everything that's sent, and nothing else is. #>
    param([hashtable]$State, $Desk, [bool]$Hello)
    $person = @{ there = $null -ne $Desk }
    if ($State.said) { $person.said = $State.said }
    return @{
        helper = "windows $Version"; can_update = $true; update_problem = Get-UpdateProblem; hello = $Hello; boot = Get-Boot; stage = $(if ($State.stage) { $State.stage } else { 'idle' })
        turn = $State.turn.id; looked = [long]$State.looked; waiting = @($State.found | Where-Object { $_ }); restart_wanted = [bool](Test-RestartWanted); kernel = Get-Build; zone = Get-Zone
        own_updates = -not (Test-Path -LiteralPath $BeforeFile); person = $person; result = $State.result
    }
}

# Windows has names of its own for time zones. These are the ones our customers are likeliest to be in; Box Beacon uses its own zone for any other.
$Zones = @{
    'GMT Standard Time' = 'Europe/London'; 'Greenwich Standard Time' = 'Atlantic/Reykjavik'; 'W. Europe Standard Time' = 'Europe/Berlin'; 'Romance Standard Time' = 'Europe/Paris'; 'Central Europe Standard Time' = 'Europe/Budapest'
    'Central European Standard Time' = 'Europe/Warsaw'; 'E. Europe Standard Time' = 'Europe/Chisinau'; 'FLE Standard Time' = 'Europe/Kiev'; 'GTB Standard Time' = 'Europe/Bucharest'; 'Turkey Standard Time' = 'Europe/Istanbul'
    'Eastern Standard Time' = 'America/New_York'; 'Central Standard Time' = 'America/Chicago'; 'Mountain Standard Time' = 'America/Denver'; 'US Mountain Standard Time' = 'America/Phoenix'; 'Pacific Standard Time' = 'America/Los_Angeles'
    'Atlantic Standard Time' = 'America/Halifax'; 'Arabian Standard Time' = 'Asia/Dubai'; 'South Africa Standard Time' = 'Africa/Johannesburg'; 'India Standard Time' = 'Asia/Kolkata'; 'Singapore Standard Time' = 'Asia/Singapore'
    'AUS Eastern Standard Time' = 'Australia/Sydney'; 'E. Australia Standard Time' = 'Australia/Brisbane'; 'W. Australia Standard Time' = 'Australia/Perth'; 'New Zealand Standard Time' = 'Pacific/Auckland'; 'UTC' = 'Etc/UTC'
}

function Get-Zone {
    <# Where this PC's clock thinks it is, by the name everything but Windows uses: "Europe/London". #>
    return "$($Zones[[TimeZoneInfo]::Local.Id])"
}

function Invoke-Round {
    <# One go: carry on with a turn, ask Box Beacon, and do what it says. #>
    $config = Get-AgentConfig
    $state = Read-Kept $StateFile
    $now = Get-Now
    if (-not $state.heard) { $state.heard = $now }
    if ($state.stage -in 'installing', 'restarting', 'checking') { Step-Turn $state $now }
    $busy = $state.stage -in 'installing', 'restarting'
    if (-not $busy -and $now - [long]$state.looked -ge $LookEvery -and $now - [long]$state.tried -ge 300) {
        $state.tried = $now
        try {
            $state.found = @(Get-Waiting (Get-Found -Online).Updates)
            $state.looked = Get-Now
        } catch { Write-AgentLog "Couldn't ask Windows for its updates: $(Format-Line $_.Exception.Message)" }
    }
    $desk = Get-Desk
    Read-Answer $state
    try {
        $answer = Invoke-BoxBeacon -Config $config -Path '/v1/updates' -Body (Get-Message $state $desk $false)
    } catch {
        $code = Get-AnswerCode $_
        Save-Kept $StateFile $state
        if ($code -eq 410) {
            Uninstall-Helper
            return
        }
        if ($now - $state.heard -gt $AloneFor) { Restore-OwnUpdates }
        Write-AgentLog "Couldn't ask Box Beacon: $(Get-ErrorDetail $_)"
        return
    }
    $state.heard = $now
    $state.Remove('said')
    if ($state.result -and "$($answer.got)" -eq "$($state.result.turn)") {
        # The picture is kept: it may be asked to look again tomorrow, when people are using it.
        $state.stage = 'idle'
        $state.last = $state.turn.id
        $state.Remove('result')
        $state.looked = 0
    }
    Set-NotByItself
    if (-not $busy) { Update-VirusList $state $now }
    if ($state.stage -in $null, '', 'idle') { Invoke-Answer $config $state $answer $desk $now }
    Save-Kept $StateFile $state
}

function Invoke-Answer {
    <# Do what Box Beacon said. There are five things it can say, and none of them is a command. #>
    param($Config, [hashtable]$State, $Answer, $Desk, [long]$Now)
    if ($Answer.renew) { Update-Certificate -Config $Config }
    if ($Answer.look -and "$($Answer.look)" -eq "$($State.last)" -and $State.before) {
        $State.result = @{ turn = "$($State.last)+"; again = $true; ended = $Now; checks = @{ well = Test-StillWell $State.before (Get-Picture) } }
    } elseif ($Answer.turn -and $Answer.turn.id) {
        Stop-ScheduledTask -TaskName $QuestionTask -ErrorAction SilentlyContinue
        try { $State.found = @(Get-Waiting (Get-Found -Online).Updates); $State.looked = Get-Now } catch { Write-AgentLog "Couldn't look again before starting: $(Format-Line $_.Exception.Message)" }
        Start-Turn $State $Answer.turn $State.found
    } elseif ($Answer.ask) {
        Show-Question $State $Answer.ask $Desk
    } elseif (Test-Wanted $Answer.helper) {
        Update-Helper $Answer.helper
    }
}

# ------------------------------------------------------------------ keeping itself up to date
# Box Beacon gives a version number and a fingerprint, and nothing more. The file comes from the
# official releases, so not even someone who had taken over your Box Beacon could make this PC run
# a program of their own.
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

function Update-Helper {
    <# Fetch a newer version, check it, try it, and only then put it in place of this one. #>
    param($Update)
    $new = Join-Path $InstallDir 'new-version.ps1'
    $wanted = "$($Update.version)"
    $step = 'fetch'
    try {
        $ProgressPreference = 'SilentlyContinue'    # the progress bar makes downloads many times slower
        try { Invoke-WebRequest "$Official/v$($Update.release)/agents/updates/boxbeacon-updates.ps1" -UseBasicParsing -TimeoutSec 15 -OutFile $new }
        catch { throw "Couldn't fetch $wanted from GitHub ($($_.Exception.Message)). Check this PC can reach raw.githubusercontent.com." }
        $step = 'check'
        if ((Get-FileHash -LiteralPath $new -Algorithm SHA256).Hash -ne $Update.sha256) { throw "The file on GitHub isn't the one Box Beacon expects, so it wasn't used." }
        $step = 'try'
        $printed = & (Join-Path $PSHOME 'powershell.exe') -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $new -Show 2>&1
        if ($LASTEXITCODE -ne 0) { throw "$wanted was tried and didn't work here ($(Format-Line "$($printed | Select-Object -First 1)")), so the old version was kept." }
        # Swapped in one move, so a power cut can't leave this PC without a helper. The old one is kept beside it.
        [IO.File]::Replace($new, $Program, (Join-Path $InstallDir 'previous-version.ps1'))
        Remove-Item $ProblemFile -ErrorAction SilentlyContinue
        Write-AgentLog "Updated from $Version to $wanted."
    } catch {
        $problem = $_.Exception.Message
        Remove-Item $new -ErrorAction SilentlyContinue
        @{ version = $wanted; step = $step; why = $problem; at = (Get-Now) } | ConvertTo-Json | Set-Content -Path $ProblemFile -Encoding UTF8
        Write-AgentLog "Not updated: $problem"
    }
}

function Update-Certificate {
    <# A new key and certificate before the old one runs out. The old one is deleted once the new one is stored. #>
    param($Config)
    $made = New-KeyAndRequest -Folder $InstallDir
    $answer = Invoke-BoxBeacon -Config $Config -Path '/v1/updates/renew' -Body @{ csr = $made.Request }
    $thumbprint = Install-SignedCertificate -Pem $answer.certificate
    $old = $Config.Thumbprint
    $Config.Thumbprint = $thumbprint
    $Config | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8
    Remove-Item "Cert:\LocalMachine\My\$old" -DeleteKey -ErrorAction SilentlyContinue
    Write-AgentLog 'Certificate renewed.'
}

# ------------------------------------------------------------------ saying yes, and taking it back
function Install-Helper {
    <# Say yes: key, certificate, fingerprint check, then the three tasks. #>
    if (-not (Test-Administrator)) { throw 'Open PowerShell with "Run as administrator", then paste the line again.' }
    if (-not $Server -or -not $Code -or -not $Fingerprint) { throw 'Copy the whole line from Box Beacon, under Update controller, Machines: it has the address, the code and the fingerprint.' }
    $who = Get-WhoElse
    if ($who) { throw "This PC's updates are already looked after by $who, so Box Beacon leaves it alone. Nothing was changed." }
    $Server = $Server.TrimEnd('/')
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

    Write-Output 'Making this PC''s own key...'
    $made = New-KeyAndRequest -Folder $InstallDir
    Write-Output "  Key kept in: $($made.Where)"
    Write-Output "Asking Box Beacon at $Server for this PC's certificate..."
    try {
        $joined = Invoke-RestMethod -Uri "$Server/api/enrol/updates" -Method Post -Body (@{ code = $Code; csr = $made.Request } | ConvertTo-Json) -ContentType 'application/json' -TimeoutSec 30 -UseBasicParsing
    } catch {
        throw "Box Beacon said no: $(Get-ErrorDetail $_)"
    }
    # The check that this really is your Box Beacon.
    $actual = Get-KeyFingerprint (ConvertTo-Certificate $joined.ca_certificate)
    Write-Output "  Fingerprint in Box Beacon: $Fingerprint"
    Write-Output "  Fingerprint that answered: $actual"
    if ((Format-Fingerprint $actual) -ne (Format-Fingerprint $Fingerprint)) {
        Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        throw 'The fingerprints do not match, so this is not your Box Beacon. Nothing was installed. Check the address in the line, and make a new one.'
    }
    Write-Output '  They match: this is your Box Beacon.'
    $thumbprint = Install-SignedCertificate -Pem $joined.certificate
    Copy-Item -LiteralPath $PSCommandPath -Destination $Program -Force
    Remove-Item $StateFile, $AppliedFile, $QuestionFile, $ProblemFile -ErrorAction SilentlyContinue    # left by an earlier install
    @{ ReportUrl = $joined.report_url; Thumbprint = $thumbprint; CaCertificate = $joined.ca_certificate; Fingerprint = $actual; Name = $joined.name } | ConvertTo-Json | Set-Content -Path $ConfigFile -Encoding UTF8
    Register-Tasks

    Write-Output "Checking the encrypted connection to $($joined.report_url)..."
    try {
        [void](Invoke-BoxBeacon -Config (Get-AgentConfig) -Path '/v1/updates' -Body (Get-Message @{} $null $true))
        Set-NotByItself
        Write-Output "Done. Box Beacon now says when $($joined.name) is updated. To take it back: powershell -ExecutionPolicy Bypass -File `"$Program`" -Uninstall"
    } catch {
        Write-Output "Installed, but the encrypted connection didn't work yet: $(Get-ErrorDetail $_)"
        Write-Output "Check this PC can reach $($joined.report_url). It keeps trying every minute, and Windows looks after its own updates until it works."
    }
}

function Register-Tasks {
    <# The three tasks: every minute, the installing, and the question. #>
    $run = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Program`""
    $system = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
    $everybody = New-ScheduledTaskPrincipal -GroupId 'S-1-5-32-545'    # whoever is signed in, with no more rights than they have
    $minute = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    foreach ($one in @(
        @{ Name = $TaskName; More = ''; Who = $system; Hours = 1; When = $minute; Words = 'Asks Box Beacon every minute whether it is this PC''s turn to be updated' }
        @{ Name = $InstallTask; More = ' -Apply'; Who = $system; Hours = 6; When = $null; Words = 'Installs the updates of one turn' }
        @{ Name = $QuestionTask; More = ' -Question'; Who = $everybody; Hours = 12; When = $null; Words = 'Asks whoever is using this PC before its updates start' }
    )) {
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ($run + $one.More)
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours $one.Hours) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
        $made = @{ TaskName = $one.Name; Action = $action; Settings = $settings; Principal = $one.Who; Description = $one.Words; Force = $true }
        if ($one.When) { $made.Trigger = $one.When }
        Register-ScheduledTask @made | Out-Null
    }
}

function Uninstall-Helper {
    <# Windows looks after its own updates again, and everything this put on the PC is taken away. #>
    if (-not (Test-Administrator)) { throw 'Open PowerShell with "Run as administrator" to take it back.' }
    Restore-OwnUpdates
    if (Test-Path $ConfigFile) { Remove-Item "Cert:\LocalMachine\My\$((Get-AgentConfig).Thumbprint)" -DeleteKey -ErrorAction SilentlyContinue }
    Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
    foreach ($name in $QuestionTask, $InstallTask, $TaskName) { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue }    # the one running this goes last
    Write-Output 'Taken back. Windows looks after its own updates again.'
}

if ($Install) { Install-Helper }
elseif ($Uninstall) { Uninstall-Helper }
elseif ($Apply) { Install-Turn }
elseif ($Question) { Show-Window }
elseif ($Show) { $state = Read-Kept $StateFile; Get-Message $state (Get-Desk) $true | ConvertTo-Json -Depth 8 }
else { Invoke-Round }
