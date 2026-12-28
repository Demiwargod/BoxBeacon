"""
Tests for the two agents written in Python: agents/python (Pis and Linux) and agents/mac.

What it checks: what each one decides to send and when to stay quiet, and that
a newer version is only ever put in place after it has been fetched from the
official address, has the right fingerprint, and has worked.
The Windows agent makes the same decisions in PowerShell. It, and all three
updating for real, are tested on real machines by tests/real_machine.py.
What it needs: nothing but the agents. A little web server here plays GitHub.
"""

import hashlib
import http.server
import importlib.util
import json
import re
import threading
import time
import urllib.error
from pathlib import Path

import pytest

from tests.conftest import not_on_windows

pytestmark = not_on_windows  # the whole file

AGENTS = Path(__file__).parent.parent / "agents"


def load(name: str):
    """One of the agents, as a module that can be tested piece by piece."""
    path = AGENTS / name
    spec = importlib.util.spec_from_file_location(path.stem + "_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


linux, mac = load("python/boxbeacon_agent.py"), load("mac/boxbeacon_mac_agent.py")
BUSY = {"id": "a", "cpu": {"load_percent": 12.5, "temp_c": 41}, "memory": {"used_percent": 43.0}, "volumes": [{"mount": "/", "used_percent": 61.2}],
        "disks": [{"name": "SSD", "health": "Healthy"}], "uptime_s": 1000, "restart_reasons": [], "neighbours": []}


def but(**changes) -> dict:
    """The same report with some parts different."""
    return {**BUSY, **changes}


# ------------------------------------------------------------------ what's worth saying at once
@pytest.mark.parametrize("agent", [linux, mac])
@pytest.mark.parametrize("now, at_once", [
    (BUSY, False),
    (but(cpu={"load_percent": 38.0, "temp_c": 44}), False),               # wobbling about, low down
    (but(cpu={"load_percent": 97.0, "temp_c": 41}), True),                # suddenly busy
    (but(cpu={"load_percent": 45.0, "temp_c": 78}), True),                # hot
    (but(volumes=[{"mount": "/", "used_percent": 70.4}]), False),         # high, but it hasn't moved much
    (but(cpu={"load_percent": 12.5}), False),                             # a sensor that comes and goes
    (but(disks=[{"name": "SSD", "health": "Warning"}]), True),            # anything that isn't a number
    (but(volumes=[]), True),                                              # a disk has gone
    (but(volumes=[*BUSY["volumes"], {"mount": "/usb", "used_percent": 3}]), True),
    (but(restart_reasons=["Updates"]), True),
    (but(uptime_s=99999), False),
])
def test_what_is_worth_saying_at_once(agent, now, at_once):
    assert agent.worth_saying(BUSY, now) is at_once
    assert agent.worth_saying(now, BUSY) is at_once  # getting better matters as much as getting worse


# ------------------------------------------------------------------ the Pi and Linux agent's side of the conversation
class Server:
    """Stands in for Box Beacon: remembers what it was sent, and gives receipts."""

    def __init__(self, quiet=120, receipts=True):
        """`quiet` is how long it lets the agent be silent. An older Box Beacon gives no receipts."""
        self.heard, self.quiet, self.receipts, self.lost = [], quiet, receipts, False

    def post(self, message):
        """Take a message the way Box Beacon would."""
        self.heard.append(message)
        if "since" in message and (self.lost or message["since"] != f"r{len(self.heard) - 1}") and self.receipts:
            self.lost = False
            raise urllib.error.HTTPError("", 409, "", None, None)
        return {"status": "ok", "quiet_s": self.quiet, **({"receipt": f"r{len(self.heard)}"} if self.receipts else {})}


def test_it_sends_everything_once_and_then_only_the_news():
    server, talk = Server(), linux.Talk()
    talk.tell(BUSY, 1000.0, server.post)
    assert server.heard == [BUSY]
    assert talk.tell(but(uptime_s=1060), 1060.0, server.post) is None and len(server.heard) == 1  # nothing new: not a word
    talk.tell(but(uptime_s=1120), 1120.0, server.post)
    assert server.heard[1] == {"id": "a", "since": "r1", "changes": {}}  # still here
    talk.tell(but(cpu={"load_percent": 99}), 1130.0, server.post)
    assert server.heard[2]["changes"] == {"cpu": {"load_percent": 99}}  # that can't wait
    talk.tell(BUSY, 1000.0 + 3600, server.post)
    assert server.heard[3] == BUSY  # once an hour, everything


def test_it_starts_again_when_box_beacon_has_lost_the_thread():
    server, talk = Server(), linux.Talk()
    talk.tell(BUSY, 1000.0, server.post)
    server.lost = True
    talk.tell(BUSY, 1200.0, server.post)
    assert "since" in server.heard[1] and server.heard[2] == BUSY


def test_an_older_box_beacon_gets_everything_every_time():
    server, talk = Server(receipts=False), linux.Talk()
    for minute in range(3):
        talk.tell(BUSY, 1000.0 + minute * 60, server.post)
    assert server.heard == [BUSY] * 3


def test_a_failure_is_passed_on_and_nothing_is_forgotten():
    server, talk = Server(), linux.Talk()
    talk.tell(BUSY, 1000.0, server.post)
    with pytest.raises(OSError):
        talk.tell(but(cpu={"load_percent": 99}), 1060.0, lambda message: (_ for _ in ()).throw(OSError("no network")))
    talk.tell(but(cpu={"load_percent": 99}), 1120.0, server.post)
    assert server.heard[-1]["changes"] == {"cpu": {"load_percent": 99}}


def test_other_devices_are_only_mentioned_once():
    printer, phone = {"ip": "192.168.1.7", "mac": "aa"}, {"ip": "192.168.1.8", "mac": "bb"}
    server, talk = Server(), linux.Talk()
    talk.tell(but(neighbours=[printer]), 1000.0, server.post)
    assert talk.tell(but(neighbours=[printer, phone]), 1060.0, server.post) is None  # a visitor can wait
    talk.tell(but(neighbours=[printer, phone]), 1120.0, server.post)
    assert server.heard[1]["changes"]["neighbours"] == [phone]
    talk.tell(but(neighbours=[phone]), 1240.0, server.post)
    assert "neighbours" not in server.heard[2]["changes"]


def test_with_the_real_box_beacon(client, auth):
    """The agent's own report and the real server, a few minutes of it."""
    from tests.conftest import TOKEN_HEADER

    def post(message):
        """What send() does, but to the test app."""
        answer = client.post("/api/agent/report", headers=TOKEN_HEADER, json=message)
        if answer.status_code != 200:
            raise urllib.error.HTTPError("", answer.status_code, "", None, None)
        sent.append(len(json.dumps(message)))
        return answer.json()

    sent, talk, report = [], linux.Talk(), {**linux.build_report("http://127.0.0.1"), "id": "real-agent"}
    for minute in range(10):
        talk.tell(report, 1000.0 + minute * 60, post)
    assert len(sent) == 5 and max(sent[1:]) < 100 < sent[0]  # one full report, then a few words every other minute
    device = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == "agent:real-agent")
    assert device["info"]["Agent"] == f"python {linux.VERSION}" and any(g["label"] == "Memory" for g in device["gauges"])
    client.delete("/api/devices/agent:real-agent", headers=auth)


# ------------------------------------------------------------------ the Mac agent, which starts afresh each time
def known(**more) -> dict:
    """What the Mac agent wrote down after its last report."""
    return {"report": BUSY, "receipt": "r1", "spoke": 1000.0, "full_at": 1000.0, "quiet": 120.0, **more}


def test_a_mac_says_the_same_things_at_the_same_times():
    assert mac.news({}, BUSY, 1000.0) is BUSY
    assert mac.news(known(), but(uptime_s=1060), 1060.0) is None
    assert mac.news(known(), but(uptime_s=1120), 1120.0) == {"since": "r1", "changes": {}}
    assert mac.news(known(), but(uptime_s=1060, disks=[]), 1060.0)["changes"] == {"disks": []}
    assert mac.news(known(), BUSY, 1000.0 + 3600) is BUSY
    assert mac.news(known(), BUSY, 900.0) is BUSY  # the Mac's clock was put back


def test_a_restart_is_news():
    assert mac.news(known(), but(uptime_s=20), 1060.0) == {"since": "r1", "changes": {"uptime_s": 20}}


def test_a_mac_forgets_politely(tmp_path):
    for text in ("", "[]", "{}", '{"report": 1}', json.dumps(known(spoke="yesterday")), json.dumps(known(receipt=""))):
        (tmp_path / "known.json").write_text(text)
        assert mac.recall(tmp_path) == {}, text
    mac.private_file(tmp_path / "known.json", json.dumps(known()))
    assert mac.recall(tmp_path) == known() and (tmp_path / "known.json").stat().st_mode & 0o777 == 0o600


def test_one_odd_answer_does_not_lose_a_macs_report(monkeypatch):
    monkeypatch.setattr(mac, "run", lambda *command, **_: "rubbish" if command[0] in ("vm_stat", "df", "netstat") else "")
    monkeypatch.setattr(mac, "run_plist", lambda *_: {"WholeDisks": 7})
    monkeypatch.setattr(mac, "address", lambda *_: [][1])
    report = mac.build_report("http://192.168.1.50")
    assert report["disks"] == [] and report["ip"] is None and report["agent_version"] == f"mac {mac.VERSION}"


# ------------------------------------------------------------------ keeping themselves up to date
@pytest.fixture(params=["linux", "mac"])
def setup(request, monkeypatch, tmp_path):
    """One of the agents installed in a folder, a pretend GitHub with a newer version on it, and what's needed to update."""
    agent = {"linux": linux, "mac": mac}[request.param]
    where = {"linux": "agents/python/boxbeacon_agent.py", "mac": "agents/mac/boxbeacon_mac_agent.py"}[request.param]
    text = (AGENTS.parent / where).read_text(encoding="utf-8")
    newer = text.replace(f'\nVERSION = "{agent.VERSION}"\n', '\nVERSION = "9.1.0"\n')
    assert newer != text
    shelf = {f"/refs/tags/v9.0.0/{where}": newer.encode()}

    class GitHub(http.server.BaseHTTPRequestHandler):
        """Gives out what's on the shelf."""

        def do_GET(self):
            """One file, or not there."""
            found = shelf.get(self.path)
            self.send_response(200 if found is not None else 404)
            self.end_headers()
            self.wfile.write(found or b"")

        def log_message(self, *_):
            """Say nothing."""

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    program = tmp_path / ("agent.py" if agent is mac else "boxbeacon_agent.py")
    program.write_text(text, encoding="utf-8")
    monkeypatch.setattr(agent, "OFFICIAL", f"http://127.0.0.1:{web.server_port}/refs/tags")
    monkeypatch.setattr(agent, "try_out", lambda _: "")
    if agent is linux:
        monkeypatch.setattr(linux, "PROGRAM", program)
        monkeypatch.setattr(linux, "PROBLEM", tmp_path / "update-problem.json")
        monkeypatch.setattr(linux, "NOTE", tmp_path / "note.json")
    else:  # it only ever uses https, which the pretend GitHub hasn't got
        real = mac.subprocess.run
        monkeypatch.setattr(mac.subprocess, "run", lambda command, **how: real([c.replace("=https", "=http") for c in command], **how))

    def update(**changes):
        """Give it an offer, the way each one gets it."""
        offer = {"release": "9.0.0", "version": "9.1.0", "sha256": hashlib.sha256(newer.encode()).hexdigest(), "again": False, **changes}
        if agent is linux:
            linux.NOTE.write_text(json.dumps(offer))
            linux.install_update()
            assert not linux.NOTE.exists()  # once is enough
        elif mac.wanted(tmp_path, offer):
            mac.install_update(tmp_path, offer)
        return "9.1.0" if 'VERSION = "9.1.0"' in program.read_text(encoding="utf-8") else agent.VERSION

    problem = (lambda: linux.update_problem()) if agent is linux else (lambda: mac.update_problem(tmp_path))
    yield agent, update, problem, shelf, monkeypatch
    web.shutdown()


def test_a_newer_version_is_put_in_place(setup):
    _, update, problem, _, _ = setup
    assert update() == "9.1.0" and problem() is None


def test_a_release_named_with_a_big_v_is_found_too(setup):
    _, update, _, shelf, _ = setup
    path, text = shelf.popitem()
    shelf[path.replace("/v9.0.0/", "/V9.0.0/")] = text
    assert update() == "9.1.0"


@pytest.mark.parametrize("offer", [
    {"version": "0.1.0"}, {"version": "9.1.0/../../evil"}, {"release": "../../someone-else/their-repo/main"}, {"release": "main"},
    {"sha256": ""}, {"sha256": "A" * 64}, {"version": None}, {"release": "9.0.0\n"}])
def test_offers_that_make_no_sense_are_ignored(setup, offer):
    agent, update, problem, _, _ = setup
    assert update(**offer) == agent.VERSION and problem() is None


def test_a_file_that_is_not_the_right_one_is_never_used(setup):
    agent, update, problem, shelf, monkeypatch = setup
    monkeypatch.setattr(agent, "try_out", lambda _: pytest.fail("it was run"))
    path = next(iter(shelf))
    shelf[path] = shelf[path] + b"\nprint('something extra')\n"
    assert update() == agent.VERSION
    assert problem()["step"] == "check" and "isn't the one Box Beacon expects" in problem()["why"]


def test_the_fingerprint_must_be_of_the_version_promised(setup):
    """Box Beacon says 9.2.0, but the file with that fingerprint is 9.1.0: something's wrong, so leave it."""
    agent, update, problem, _, _ = setup
    assert update(version="9.2.0") == agent.VERSION and problem()["step"] == "check"


def test_a_version_that_does_not_work_is_not_kept(setup):
    agent, update, problem, _, monkeypatch = setup
    monkeypatch.setattr(agent, "try_out", lambda _: "ZeroDivisionError: division by zero")
    assert update() == agent.VERSION
    assert problem() == {"version": "9.1.0", "step": "try", "why": "9.1.0 was tried and didn't work here (ZeroDivisionError: division by zero), so the old version was kept."}
    monkeypatch.setattr(agent, "try_out", lambda _: "")
    assert update() == agent.VERSION          # not again today...
    assert update(again=True) == "9.1.0"      # ...unless someone says so
    assert problem() is None


def test_no_way_through_to_github(setup):
    agent, update, problem, shelf, monkeypatch = setup
    shelf.clear()
    assert update() == agent.VERSION
    assert problem()["step"] == "fetch" and "release 9.0.0 isn't there" in problem()["why"] and "raw.githubusercontent.com" in problem()["why"]


def test_a_problem_is_forgotten_after_a_day(setup, tmp_path):
    agent, update, problem, _, monkeypatch = setup
    monkeypatch.setattr(agent, "try_out", lambda _: "no")
    update()
    file = tmp_path / "update-problem.json"
    file.write_text(json.dumps({**json.loads(file.read_text()), "at": time.time() - 86401}))
    assert problem() is None


@pytest.mark.parametrize("agent", [linux, mac])
def test_the_address_of_the_official_releases_is_built_in(agent):
    assert agent.OFFICIAL == "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
    text = Path(agent.__file__).read_text(encoding="utf-8")
    assert len(re.findall(r"^OFFICIAL = ", text, re.M)) == 1 and "OFFICIAL" not in " ".join(re.findall(r"environ.*", text))


def test_each_disk_is_listed_once(monkeypatch):
    """systemd gives a service its own /tmp on the same disk, and the page showed one disk three times."""
    part = lambda device, mount, kind="ext4": type("Part", (), {"device": device, "mountpoint": mount, "fstype": kind})()  # noqa: E731
    monkeypatch.setattr(linux.psutil, "disk_partitions", lambda all: [
        part("/dev/root", "/"), part("/dev/root", "/tmp"), part("/dev/root", "/var/tmp"), part("/dev/sda1", "/mnt/nvme", "btrfs"), part("/dev/loop1", "/snap/x", "squashfs"), part("/dev/mmcblk0p1", "/boot/firmware", "vfat")])
    monkeypatch.setattr(linux.psutil, "disk_usage", lambda _: type("Usage", (), {"percent": 40.0, "total": 10})())
    monkeypatch.setenv("BOXBEACON_DISKS", "/srv, /")
    assert [disk["mount"] for disk in linux.disks()] == ["/", "/mnt/nvme", "/srv"]


def test_docker_answering_oddly_does_not_stop_the_agent(monkeypatch, tmp_path):
    """Docker answers with an object when something's wrong, and a container being removed may have no name."""
    answers = [{"message": "server error"}, [{"State": "restarting", "Names": [], "Id": "0123456789abcdef"}, {"State": "running", "Status": None}], None, {"message": "gone"}, []]

    class Docker:
        """Stands in for the connection to Docker."""

        def __init__(self, _):
            """Nothing to open."""

        def request(self, *_):
            """Nothing to ask."""

        def getresponse(self):
            """The next odd answer."""
            return type("Answer", (), {"read": lambda _self: json.dumps(answers.pop(0)).encode()})()

        def close(self):
            """Nothing to close."""

    (tmp_path / "docker.sock").touch()
    monkeypatch.setenv("DOCKER_SOCKET", str(tmp_path / "docker.sock"))
    monkeypatch.setattr(linux, "_UnixHTTPConnection", Docker)
    assert linux.docker_containers() == ([], {}, None)
    issues, info, found = linux.docker_containers()
    assert issues == [{"name": "Docker", "level": "crit", "detail": "Restarting: 0123456789ab"}] and info["Containers"] == "1 running / 2 total"
    assert [(c["name"], c["state"], c["health"], c["addresses"], c["ports"]) for c in found] == [("0123456789ab", "restarting", "", [], []), ("?", "running", "", [], [])]
