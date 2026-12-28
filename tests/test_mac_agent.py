"""
Tests for agents/mac/boxbeacon_mac_agent.py.

A real Mac isn't needed: the readings are worked out from samples of what
macOS's own commands print, and joining is done for real against Box Beacon's
encrypted port, so the key, certificate and fingerprint steps are all tried.
"""

import hashlib
import importlib.util
import json
import shlex
import shutil
from pathlib import Path

import pytest

from app import pki
from app.hardware import build_pc_device
from app.config import DEFAULTS

from tests.conftest import not_on_windows

pytestmark = not_on_windows  # the whole file

SPEC = importlib.util.spec_from_file_location("mac_agent", Path(__file__).parent.parent / "agents/mac/boxbeacon_mac_agent.py")
mac = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mac)

TOP = "Processes: 480 total\nCPU usage: 50.0% user, 25.0% sys, 25.0% idle\nProcesses: 481 total\nCPU usage: 5.26% user, 10.52% sys, 84.21% idle\n"
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               50000.
Pages active:                            300000.
Pages wired down:                        100000.
Pages purgeable:                          20000.
"Translation faults":                 123456789.
Anonymous pages:                         220000.
Pages occupied by compressor:             50000.
"""
DF = """Filesystem     1024-blocks      Used Available Capacity iused      ifree %iused  Mounted on
/dev/disk3s1s1   482797652  11204340 200000000     6%  404167 2000000000    0%   /
devfs                  205       205         0   100%     710          0  100%   /dev
/dev/disk3s6     482797652   2097152 200000000     2%       2 2000000000    0%   /System/Volumes/VM
/dev/disk3s5     482797652 250000000 200000000    56% 1500000 2000000000    0%   /System/Volumes/Data
/dev/disk5s1     976000000 900000000  76000000    93%     100  760000000    0%   /Volumes/Photo Archive
//sam@nas/share 1000000000 100000000 900000000    10%     100  900000000    0%   /Volumes/share
map auto_home            0         0         0   100%       0          0     -   /System/Volumes/Data/home
"""
PORTS = "\nHardware Port: Wi-Fi\nDevice: en0\nEthernet Address: aa\n\nHardware Port: Thunderbolt Bridge\nDevice: bridge0\nEthernet Address: bb\n"
NETSTAT = """Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll
lo0        16384 <Link#1>                        1000     0     100000     1000     0     100000     0
en0        1500  <Link#6>    aa:bb:cc:dd:ee:ff 9000000     3 9000000000  4000000     2 1000000000     0
en0        1500  192.168.1     192.168.1.52    9000000     - 9000000000  4000000     - 1000000000     -
bridge0    1500  <Link#9>    36:00:00:00:00:00       0     0          0        0     0          0     0
"""


def test_processor_uses_the_second_look():
    assert mac.cpu_percent(TOP) == 15.8
    assert mac.cpu_percent("") is None


def test_memory_the_way_activity_monitor_counts_it():
    got = mac.memory(VM_STAT, 16 * 1024 ** 3)
    assert got == {"used_percent": round(350000 * 16384 / (16 * 1024 ** 3) * 100, 1), "total_bytes": 16 * 1024 ** 3}
    assert mac.memory("", 1) == {} and mac.memory(VM_STAT, None) == {}


def test_disks_leave_out_the_systems_own_parts_and_network_drives():
    got = mac.volumes(DF)
    assert [v["mount"] for v in got] == ["Macintosh HD", "Photo Archive"]
    assert got[0]["used_percent"] == 58.6 and got[1]["used_percent"] == 92.2


def test_battery():
    assert mac.battery([{"DesignCapacity": 5000, "AppleRawMaxCapacity": 4300, "MaxCapacity": 100, "CurrentCapacity": 80,
                         "CycleCount": 312, "ExternalConnected": True}]) == \
        {"health_percent": 86, "charge_percent": 80, "cycles": 312, "plugged_in": True}
    assert mac.battery(None) is None and mac.battery([{}]) is None  # a Mac mini has none


def test_network_lists_what_carried_something():
    assert mac.network(PORTS, NETSTAT) == [{"name": "Wi-Fi", "errors": 5}]


def test_a_report_never_holds_the_serial_number(monkeypatch):
    hardware = {"SPHardwareDataType": [{"machine_name": "iMac", "chip_type": "Apple M4", "serial_number": "C02SECRET"}]}
    monkeypatch.setattr(mac, "run", lambda *command, **_: json.dumps(hardware) if command[0] == "system_profiler" else
                        "26.1" if command[0] == "sw_vers" else "")
    monkeypatch.setattr(mac, "run_plist", lambda *_: None)
    report = mac.build_report("http://192.168.1.50")
    assert "C02SECRET" not in json.dumps(report)
    assert report["os"] == "macOS 26.1" and report["model"] == "iMac"


def test_its_page_says_mac_not_windows():
    report = {"os": "macOS 26.1", "hostname": "Design iMac", "cpu": {"load_percent": 12}, "memory": {"used_percent": 40},
              "volumes": [{"mount": "Macintosh HD", "used_percent": 92, "total_bytes": 10 ** 12}]}
    device = build_pc_device({"id": "pc-1", "name": "Design iMac", "system": "mac"}, report, 1000.0, DEFAULTS, now=1010.0)
    assert device.category == "mac" and device.info["System"] == "macOS 26.1" and "Windows" not in device.info
    assert device.status.label == "crit" and not any(c.name == "Restart" for c in device.checks)


# ------------------------------------------------------------------ joining for real
@pytest.fixture
def ready(client, auth, monkeypatch, tmp_path):
    """Secure agents switched on, and a Mac made of a folder: its web requests go to the test app where they must."""
    client.post("/api/agents/setup", headers=auth)
    client.put("/api/agents/address", headers=auth, json={"address": "127.0.0.1:8080"})
    straight = mac.ask

    def ask(url, body=None, context=None, headers=None):
        """Enrolment goes to the test app; the encrypted port is a real one on this machine, so that's left alone."""
        if context:
            return straight(url, body, context, headers)
        path = url.removeprefix("http://127.0.0.1:8080")
        answer = client.post(path, json=body) if body is not None else client.get(path, headers=headers)
        if answer.status_code != 200:
            raise mac.AgentProblem(answer.json()["detail"])
        return answer.content

    monkeypatch.setattr(mac, "ask", ask)
    monkeypatch.setattr(mac, "run", lambda *command, **_: "26.1" if command[0] == "sw_vers" else "")
    monkeypatch.setattr(mac, "run_plist", lambda *_: None)
    monkeypatch.setattr(mac, "JOB", tmp_path / "job.plist")
    monkeypatch.setattr(mac.subprocess, "run", quiet_launchctl(mac.subprocess.run))
    yield client, auth, tmp_path / "BoxBeacon"
    client.delete("/api/agents", headers=auth)  # leave nothing set up for the next test


def quiet_launchctl(real):
    """Let openssl run for real, but pretend about launchctl, which only a Mac has."""
    def run(command, **options):
        """Stand-in for subprocess.run."""
        if command[0] == "launchctl":
            return None
        return real(command, **options)
    return run


def add(client, auth, name):
    """Add a Mac in Settings, and take its line apart the way the Mac's Terminal would."""
    line = client.post("/api/agents/pcs", headers=auth, json={"name": name, "system": "mac"}).json()["added"]["install_line"]
    assert line.startswith("curl -fsS -H 'X-Enrol-Code: ") and "| sudo python3 -c " in line
    words = shlex.split(line.split('" install ')[1])
    given = dict(zip(words[::2], words[1::2]))
    program = client.get("/api/enrol/mac", headers={"X-Enrol-Code": given["--code"]}).content
    assert given["--server"] == "http://127.0.0.1:8080" and given["--program"] == hashlib.sha256(program).hexdigest() and line.count(given["--program"]) == 2
    return given["--code"], given["--fingerprint"], given["--program"]


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_a_mac_joins_reports_and_renews(ready):
    client, auth, folder = ready
    mac.install("http://127.0.0.1:8080/", *add(client, auth, "Design iMac"), folder)
    assert {p.name for p in folder.iterdir()} == {"agent.py", "key.pem", "certificate.pem", "box-beacon.pem", "config.json", "known.json"}
    assert (folder / "key.pem").stat().st_mode & 0o777 == (folder / "known.json").stat().st_mode & 0o777 == 0o600
    assert (folder / "agent.py").read_text() == Path(mac.__file__).read_text()
    device = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["name"] == "Design iMac")
    assert device["type"] == "computer" and device["info"]["System"] == "macOS 26.1"
    # Nearly run out: the next report swaps the certificate, and the one after uses the new one.
    from app.main import secure
    pc = next(p for p in secure.pcs().values() if p["name"] == "Design iMac")
    before, pc["cert_expires"] = (folder / "certificate.pem").read_text(), 1.0
    assert mac.report(folder) == "nothing new"  # a minute later nothing has changed, so not a word is sent
    minutes_later(folder)
    assert mac.report(folder) != "nothing new"
    assert (folder / "certificate.pem").read_text() != before and not (folder / "new-key.pem").exists()
    minutes_later(folder)
    mac.report(folder)
    client.delete(f"/api/agents/pcs/{pc['id']}", headers=auth)
    minutes_later(folder)
    with pytest.raises(mac.AgentProblem, match="removed from Box Beacon"):
        mac.report(folder)


def minutes_later(folder):
    """Put back the time the Mac last spoke, so it's due to say something."""
    kept = json.loads((folder / "known.json").read_text())
    (folder / "known.json").write_text(json.dumps({**kept, "spoke": kept["spoke"] - 300}))


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_a_mac_sends_only_the_news_and_starts_again_if_asked(ready, monkeypatch):
    client, auth, folder = ready
    mac.install("http://127.0.0.1:8080", *add(client, auth, "Studio Mac"), folder)
    sent, straight = [], mac.post
    monkeypatch.setattr(mac, "post", lambda url, body, context=None: sent.append(body) or straight(url, body, context))
    minutes_later(folder)
    mac.report(folder)
    assert list(sent[0]) == ["since", "changes"] and sent[0]["changes"] == {}
    from app.main import pc_reports, secure
    pc_reports.pop(next(p["id"] for p in secure.pcs().values() if p["name"] == "Studio Mac"))  # Box Beacon has lost it
    minutes_later(folder)
    mac.report(folder)
    assert "since" in sent[1] and sent[2]["os"] == "macOS 26.1"


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_a_wrong_fingerprint_installs_nothing(ready):
    client, auth, folder = ready
    code, own, program = add(client, auth, "Other Mac")
    with pytest.raises(mac.AgentProblem, match="isn't the one your Box Beacon made"):  # someone changed the agent on its way here
        mac.install("http://127.0.0.1:8080", code, own, "0" * 64, folder)
    assert not folder.exists()
    wrong = pki.key_fingerprint(pki.agent_key_from_code(pki.new_recovery_code()).public_key())
    with pytest.raises(mac.AgentProblem, match="don't match"):
        mac.install("http://127.0.0.1:8080", code, wrong, program, folder)
    assert not folder.exists() and not folder.with_name("BoxBeacon.new").exists()
    with pytest.raises(mac.AgentProblem):
        mac.install("http://127.0.0.1:8080", code, wrong, program, folder)  # and the code can't be used again
