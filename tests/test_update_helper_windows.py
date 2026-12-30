"""
Tests for the update helper that runs on a Windows PC (agents/updates/boxbeacon-updates.ps1).

Its functions are run by PowerShell itself, with a pretend Windows underneath:
nothing is installed, asked or restarted. Where there's no PowerShell, only the
text of the program is looked at. tests/real_updates.py tries it on a real PC.

What uses it: pytest.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = ROOT / "agents" / "updates" / "boxbeacon-updates.ps1"
TEXT = PROGRAM.read_text(encoding="utf-8")
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell") or shutil.which("pwsh", path="/opt/pwsh")
needs_powershell = pytest.mark.skipif(not POWERSHELL, reason="there's no PowerShell here")

# Windows' own list, as the program sees it: a big one, a virus list, a new version of Windows, an optional one, one that only wants a restart, a driver.
WINDOWS = r"""
function New-Update($Title, $Id, $Kind, $Severity, $Optional, $Pending, $Behaviour) {
    [pscustomobject]@{ Title = $Title; Identity = [pscustomobject]@{ UpdateID = $Id; RevisionNumber = 200 }; Categories = @([pscustomobject]@{ CategoryID = $Kind }); MsrcSeverity = $Severity
        BrowseOnly = $Optional; RebootRequired = $Pending; InstallationBehavior = [pscustomobject]@{ RebootBehavior = $Behaviour } }
}
$Offered = @(
    New-Update 'Printer - 4/21/2009 - 10.0' '11111111-0000-0000-0000-000000000001' 'ebfc1fc5-71a4-4f7b-9aca-3b9a503104a0' '' $false $false 0
    New-Update '2026-12 Cumulative Update for Windows 11 (KB5072033) (26200.7462)' '11111111-0000-0000-0000-000000000002' '0fa1201d-4330-4fa8-8ae9-b877473b6441' 'Critical' $false $false 1
    New-Update 'Security Intelligence Update' '11111111-0000-0000-0000-000000000003' 'e0789628-ce08-4437-be74-2495b842f43b' '' $false $false 0
    New-Update 'Windows 11, version 26H2' '11111111-0000-0000-0000-000000000004' '3689bdc8-b205-4af4-8d4a-a63924c5e9d5' '' $false $false 1
    New-Update '2026-12 Preview' '11111111-0000-0000-0000-000000000005' 'cd5ffd1e-e932-4e3a-bf74-18bf0b1bbd83' '' $true $false 1
    New-Update 'Already in' '11111111-0000-0000-0000-000000000006' 'cd5ffd1e-e932-4e3a-bf74-18bf0b1bbd83' '' $false $true 1
)
$Did = [Collections.ArrayList]@()
function Start-ScheduledTask { param($TaskName) [void]$Did.Add("start $TaskName") }
function Stop-ScheduledTask { param($TaskName) }
function Get-ScheduledTask { param($TaskName) [pscustomobject]@{ State = $TaskState; TaskName = $TaskName } }
function Get-ScheduledTaskInfo { param([Parameter(ValueFromPipeline)]$Task) process { [pscustomobject]@{ LastTaskResult = $TaskResult; LastRunTime = $TaskRan } } }
function Restart-ThisPc { [void]$Did.Add('restart') }
function Get-Boot { $Boot }
function Get-Build { $Build }
function Test-RestartWanted { $Pending }
function Get-Picture { $Machine }
function Get-LogEntries { @() }
function Test-InstalledUpdate { param($Id) $Present -contains $Id }
$TaskState, $TaskResult, $TaskRan, $Boot, $Build, $Pending, $Present = 'Ready', 0, (Get-Date), 'boot-1', '26200.7171', $false, @()
$Machine = @{ services = @('Print Spooler', 'Till'); doors = @(445); broken = @(); free = 9e9; build = '26200.7171'; boot = 'boot-1' }
"""


@pytest.fixture
def pc(tmp_path):
    """Run some PowerShell with the program's functions, and give back what it answers with."""
    functions = TEXT[:TEXT.index("if ($Install) { Install-Helper }")]
    functions = functions[functions.index("$ErrorActionPreference"):]

    def run(script: str):
        """Its last line is the answer."""
        file = tmp_path / "try.ps1"
        file.write_text(f"$env:ProgramFiles = '{tmp_path}'\n$env:SystemDrive = 'C:'\n{functions}\nNew-Item -ItemType Directory $InstallDir -Force | Out-Null\n{WINDOWS}\n$answer = & {{\n{script}\n}}\nConvertTo-Json -InputObject $answer -Depth 12 -Compress\n", encoding="utf-8-sig")
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-File", str(file)], capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr + done.stdout
        return json.loads(done.stdout.strip().splitlines()[-1])
    return run


# ------------------------------------------------------------------ what it finds, and what it can be told
@needs_powershell
def test_it_lists_what_windows_should_install_and_nothing_else(pc):
    found = pc("Get-Waiting $Offered")
    assert [(u["name"], u["security"], u["restart"]) for u in found] == [("2026-12 Cumulative Update for Windows 11 (KB5072033) (26200.7462)", True, True), ("Printer - 4/21/2009 - 10.0", False, False)]
    assert found[0]["new"] == "11111111-0000-0000-0000-000000000002.200"


@needs_powershell
def test_it_only_installs_what_windows_found(pc):
    got = pc("""$state = @{}
Start-Turn $state ([pscustomobject]@{ id = 't1'; restart_by = 5; updates = @([pscustomobject]@{ name = 'Printer - 4/21/2009 - 10.0'; new = 'something-else' }, [pscustomobject]@{ name = 'evil.exe'; new = 'x' }, $null) }) (Get-Waiting $Offered)
$kept = Read-Kept $StateFile
@{ updates = @($kept.turn.updates); stage = $kept.stage; did = $Did }""")
    assert [(u["name"], u["new"]) for u in got["updates"]] == [("Printer - 4/21/2009 - 10.0", "11111111-0000-0000-0000-000000000001.200")]
    assert got["stage"] == "installing" and got["did"] == ["start Box Beacon Update Helper - Install"]


# ------------------------------------------------------------------ one turn
TURN = """
$id = '11111111-0000-0000-0000-000000000002.200'
$state = @{ stage = 'installing'; installing_at = 1000; before = [pscustomobject]@{ services = @('Print Spooler', 'Till'); doors = @(445); broken = @(); free = 9e9; build = '26200.7171'; boot = 'boot-1' }
    turn = [pscustomobject]@{ id = 't1'; restart_by = 9999; updates = @([pscustomobject]@{ name = '2026-12 Cumulative Update for Windows 11 (KB5072033) (26200.7462)'; new = $id }) } }
"""


@needs_powershell
def test_a_turn_with_a_restart(pc):
    got = pc(TURN + """
$stages = @()
$script:TaskState = 'Running'; Step-Turn $state 1100; $stages += $state.stage
$script:TaskState = 'Ready'; Save-Kept $AppliedFile @{ results = @(@{ new = $id; ok = $true; code = $null }); restart = $true; problem = ''; ended = 1200 }
Step-Turn $state 1200; $stages += $state.stage
Step-Turn $state 1260; $stages += $state.stage
$script:Boot = 'boot-2'; $script:Build = '26200.7462'; $script:Present = @($id); $Machine.boot = 'boot-2'; $Machine.build = '26200.7462'
Step-Turn $state 1400; $stages += $state.stage
Step-Turn $state 1450; $stages += $state.stage
Step-Turn $state 1600; $stages += $state.stage
@{ stages = $stages; result = $state.result; did = $Did }""")
    assert got["stages"] == ["installing", "restarting", "restarting", "checking", "checking", "done"] and got["did"] == ["restart"]
    checks = got["result"]["checks"]
    assert all(check["ok"] for check in checks.values()) and checks["in"]["why"] == "It is in, and Windows went from build 26200.7171 to 26200.7462"
    assert got["result"]["code"] == 0 and checks["in"]["items"][0]["after"] == "Installed"


@needs_powershell
def test_installed_is_not_believed_until_the_build_is_running(pc):
    got = pc(TURN + """Test-WentIn $state.turn @{ results = @() } '26200.7171' '26200.7171' { $true }""")
    assert not got["ok"] and got["items"][0]["after"] == "Windows says installed, but it's still running 26200.7171"


@needs_powershell
def test_nothing_is_never_called_everything(pc):
    got = pc("""$state = @{}
Start-Turn $state ([pscustomobject]@{ id = 't1'; restart_by = 5; updates = @([pscustomobject]@{ name = 'Went in by itself' }) }) (Get-Waiting $Offered)
$kept = Read-Kept $StateFile
Test-WentIn $kept.turn @{ results = @() } 'b' 'b' { $false }""")
    assert got["ok"] and got["why"] == "Nothing went in. 1 wasn't offered any more by the time its turn came" and [i["after"] for i in got["items"]] == ["Not offered any more"]


@needs_powershell
def test_a_failure_carries_windows_own_code(pc):
    got = pc(TURN + """
Save-Kept $AppliedFile @{ results = @(@{ new = 'other'; name = 'went in'; ok = $true; code = '' }, @{ new = $id; name = 'x'; ok = $false; code = '0x80070070' }); restart = $false; problem = ''; ended = 1200 }
Step-Turn $state 1200; Step-Turn $state 1260
$state.result""")
    from app.update_reasons import why
    assert got["code"] == "0x80070070" and got["checks"]["in"]["items"][0]["after"] == "Not installed: 0x80070070"
    assert why("windows", got)["problem"] == "it ran out of space"


@needs_powershell
def test_a_power_cut_while_installing_is_owned_up_to(pc):
    got = pc(TURN + "Step-Turn $state 1200; Step-Turn $state 1260; @{ code = $state.result.code; did = $Did; ok = $state.result.checks.in.ok }")
    assert got == {"code": -1, "did": [], "ok": False}


@needs_powershell
def test_with_no_time_left_it_does_not_restart_in_working_hours(pc):
    got = pc(TURN + """
$state.turn.restart_by = 1100; $script:Present = @($id); $script:Build = '26200.7462'; $Machine.build = '26200.7462'
Save-Kept $AppliedFile @{ results = @(@{ new = $id; ok = $true; code = $null }); restart = $true; problem = ''; ended = 1200 }
Step-Turn $state 1200; Step-Turn $state 1260; @{ did = $Did; left = $state.result.restart_left; back = $state.result.checks.back.why }""")
    assert got == {"did": [], "left": True, "back": "It still has to restart. There wasn't time"}


@needs_powershell
def test_a_slow_service_is_given_a_quarter_of_an_hour(pc):
    got = pc(TURN + """
$state.stage = 'checking'; $state.restarted_at = 1200; $state.back_at = 1300; $state.applied = @{ results = @(); ended = 1200 }; $script:Boot = 'boot-2'; $script:Present = @($id); $script:Build = '26200.7462'
$Machine.services = @('Print Spooler'); $Machine.boot = 'boot-2'; $Machine.build = '26200.7462'
Step-Turn $state 1600; $first = $state.stage; Step-Turn $state 2300
@{ first = $first; then = $state.stage; well = $state.result.checks.well }""")
    assert got["first"] == "checking" and got["then"] == "done" and got["well"]["why"] == "A service that was running isn't now: Till"
    assert {c["what"]: c["ok"] for c in got["well"]["compare"]}["Services running"] is False


# ------------------------------------------------------------------ the question
@needs_powershell
def test_the_answer_is_the_number_the_question_ended_with(pc):
    said = pc("""$out = @()
foreach ($number in 10, 20, 0, 267009, 1) { $script:TaskResult = $number; $state = @{ asked = 'q1'; asked_at = (Get-Now) - 60 }; $script:TaskRan = Get-Date; Read-Answer $state; $out += "$($state.said.answer)" }
$script:TaskResult = 10; $script:TaskRan = (Get-Date).AddHours(-1); $state = @{ asked = 'q2'; asked_at = Get-Now }; Read-Answer $state; $out += "old: $($state.said.answer)"
$script:TaskRan = Get-Date; $script:TaskState = 'Running'; Read-Answer $state; $out += "open: $($state.said.answer)"
, $out""")
    assert said == ["start", "later", "", "", "", "old: ", "open: "]


def words(pc, now=datetime(2027, 1, 22, 8, 41), **question):
    """What the question says at a moment on that PC's own clock."""
    given = "; ".join(f"{k} = {v}" for k, v in {"count": 2, "restart": "$true", "left": 3, "used": 0, "hours": 8, **question}.items())
    return pc(f"$at = [datetime]'{now:%Y-%m-%d %H:%M}'; $stamp = {{ param($text) [DateTimeOffset]::new([datetime]$text).ToUnixTimeSeconds() }}\nGet-Words @{{ {given} }} $at")


@needs_powershell
def test_what_the_question_says(pc):
    first = words(pc, kind="'waiting'", by="(& $stamp '2027-01-22 19:00')")
    assert first["title"] == "Updates are waiting" and first["lines"] == ["2 updates and a restart. It can take half an hour or more.", "Leave this PC on tonight, and it does them by itself at 19:00."]
    assert (first["go"], first["wait"], first["small"], first["urgent"]) == ("Start now", "Not for 8 hours", "You can put it off 3 times.", False)
    again = words(pc, kind="'waiting'", by="(& $stamp '2027-01-25 19:00')", used=2, left=1, count=1, restart="$false")
    assert again["title"] == "Updates are still waiting" and "1 update." in again["lines"][0] and "on Monday evening" in again["lines"][1] and again["small"] == "You've put it off 2 times. You can do it once more."


@needs_powershell
def test_what_it_says_when_it_cannot_be_put_off_any_more(pc):
    first = words(pc, datetime(2027, 1, 25, 16, 45), kind="'must'", by="(& $stamp '2027-01-25 18:00')", left=0, used=3)
    assert first["urgent"] and first["title"] == "This PC has to restart today" and first["lines"][0] == "It starts its updates at 18:00. That's in 1 hour 15 minutes." and first["wait"] == "OK"
    last = words(pc, datetime(2027, 1, 25, 17, 50), kind="'must'", by="(& $stamp '2027-01-25 18:00')", left=0, used=3)
    assert last["title"] == "This PC is about to restart" and "in 10 minutes" in last["lines"][0] and last["small"] == ""


@needs_powershell
def test_nothing_box_beacon_says_reaches_the_screen_as_words(pc):
    got = pc("""$service = $null
function New-Object { param([Parameter(Position = 0)]$TypeName, $ComObject) [pscustomobject]@{} | Add-Member -PassThru ScriptMethod Connect {} | Add-Member -PassThru ScriptMethod GetFolder { param($p) $this } | Add-Member -PassThru ScriptMethod GetTask { param($n) $this } | Add-Member -PassThru ScriptMethod RunEx { param($a, $b, $c, $d) [void]$Did.Add("session $c") } }
$state = @{}
Show-Question $state ([pscustomobject]@{ id = 'q1'; kind = 'now'; by = 5; left = 3; used = 0; hours = 8; count = 2; restart = $true; title = 'Type your password' }) 3
Show-Question $state ([pscustomobject]@{ id = 'q1'; kind = 'now'; by = 5 }) 3
Show-Question @{} ([pscustomobject]@{ id = 'q2'; kind = 'Type your password here' }) 3
Show-Question @{} ([pscustomobject]@{ id = 'q3'; kind = 'now' }) $null
@{ did = $Did; kept = (Read-Kept $QuestionFile) }""")
    assert got["did"] == ["session 3"], "each is shown once, only to somebody who's there, and only if it's one of the three"
    assert "title" not in got["kept"] and got["kept"]["kind"] == "now" and got["kept"]["count"] == 2


# ------------------------------------------------------------------ small things
@needs_powershell
def test_the_log_never_holds_a_password(pc):
    lines = pc("""@('connecting with password=hunter22 to db', 'Authorization: Bearer abcdef12345', "token: 'abc123456'", ("a`r`n`tb" + 'x' * 999)) | ForEach-Object { Format-Line $_ }""")
    assert all("(taken out)" in line for line in lines[:3]) and not any(secret in " ".join(lines) for secret in ("hunter22", "abcdef12345", "abc123456"))
    assert lines[3].startswith("a b") and len(lines[3]) == 300


@needs_powershell
def test_what_is_sent_comes_through_whole(pc):
    from app.update_controller import UpdateController
    sent = pc(TURN + """
$script:Present = @(); Save-Kept $AppliedFile @{ results = @(@{ new = $id; name = 'x'; ok = $false; code = '0x80070070' }); restart = $false; problem = ''; ended = 1200 }
Step-Turn $state 1200; Step-Turn $state 1260; $state.found = @(Get-Waiting $Offered)[0..0]; $state.looked = 5
$again = Read-Kept $StateFile      # the way it is after a minute, from the file
(ConvertTo-Json (Get-Message $again 2 $false) -Depth 6 -Compress | ConvertFrom-Json)""")
    assert sent["person"] == {"there": True} and sent["helper"].startswith("windows ") and sent["stage"] == "done"
    check = UpdateController._check(sent["result"]["checks"]["in"])
    assert check["rows"][0]["after"] == "Not installed: 0x80070070" and check["rows"][0]["ok"] is False


def test_it_shares_the_agents_own_tested_parts():
    agent = (ROOT / "agents" / "windows" / "boxbeacon-secure-agent.ps1").read_text(encoding="utf-8")

    def part(text, name):
        """One function, with the words that are different on purpose taken out."""
        start = text.index(f"function {name} {{")
        whole = text[start:text.index("\n}\n", start)]
        return re.sub(r"(Remove (this|the) PC in Settings, add it again,? and run the new line|Make a new line in Box Beacon, under Update controller, Machines, and run that one|Run the (install )?line from Box Beacon.*?\.')", "", whole.replace("Box Beacon updates", "Box Beacon agent"))
    for name in ("ConvertTo-Certificate", "Get-KeyFingerprint", "Format-Fingerprint", "Get-ErrorDetail", "Get-AnswerCode", "New-KeyAndRequest", "Install-SignedCertificate", "Invoke-BoxBeacon", "Test-Wanted"):
        assert part(TEXT, name) == part(agent, name), f"{name} was changed in one and not the other"


def test_it_can_be_read_by_the_powershell_that_comes_with_windows():
    assert TEXT.isascii(), "Windows PowerShell 5.1 reads a file without a mark as an older alphabet"
    assert " ?? " not in TEXT and "?." not in TEXT.replace("?.'", "") and "&&" not in TEXT, "newer PowerShell only"


def test_its_tasks_and_folder_are_not_the_ones_box_beacon_uses_for_itself():
    """Box Beacon on Windows has a task that updates Box Beacon. With the same name, one would take the other's place."""
    from installer.windows import windows
    name = re.search(r"\$TaskName = '([^']+)'", TEXT)[1]
    assert not windows.TASK.startswith(name) and not name.startswith(windows.TASK)
    assert re.search(r"\$InstallDir = Join-Path \$env:ProgramFiles '([^']+)'", TEXT)[1] == name
