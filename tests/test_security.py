"""
Tests for what someone hostile might try, and for one odd machine spoiling things for everyone.

What they cover:
    * getting to a page without signing in, by making a request look like something else;
    * trying hundreds of passwords at the same moment;
    * hostile code in a page, and an agent's install program changed on its way;
    * an agent that sends nonsense, on purpose or not: the pages and the alerts carry on;
    * a printer, a switch or an agent sending more than anyone could need.

What they need: the app itself (tests/conftest.py). Nothing is really attacked and no network is used.
"""

import asyncio
import base64
import copy
import gzip
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from app import ipp
from app.pi_installer import NOT_OURS, checked_line, fingerprint_of
from tests.conftest import TOKEN_HEADER, not_on_windows
from tests.test_printers import Arriving

STATIC = Path(__file__).parent.parent / "app" / "static"


# ------------------------------------------------------------------ getting in without signing in
def test_the_login_goes_by_the_page_that_opens_not_by_what_the_visitor_calls_it(client, monkeypatch):
    """The address of a request is put together from what the visitor sent. Older web frameworks let the site's name change the page's."""
    from starlette.datastructures import URL
    from starlette.requests import HTTPConnection
    monkeypatch.setattr(HTTPConnection, "url", property(lambda self: URL("http://x/healthz?/api/settings")))
    assert client.get("/api/settings").status_code == 401
    assert client.get("/healthz").status_code == 200


@pytest.mark.parametrize("path", ["/static/logo.svg/%2e%2e/app.js", "/static/logo.svg%2f..%2fapp.js", "/healthz/%2e%2e/api/settings", "/api/enrol/%2e%2e/settings",
                                  "/api/updater/x", "/healthzz", "//api/settings", "/API/settings"])
def test_starting_like_an_open_page_is_not_enough(client, path):
    assert client.get(path).status_code == 401


def test_the_open_pages_still_open(client):
    assert client.get("/static/logo.svg").status_code == 200 and client.get("/auth/signin").status_code == 200
    assert client.get("/api/updater/instructions", headers=TOKEN_HEADER).status_code == 200
    assert client.get("/api/enrol/linux").status_code == 403  # it wants a code, not a login


# ------------------------------------------------------------------ guessing passwords
def test_only_a_few_passwords_can_be_tried_at_once(client, monkeypatch):
    """Waiting longer after each wrong one is no use against a program that sends hundreds together."""
    from app import main
    looked_at = []
    monkeypatch.setattr(main.users, "by_password", lambda name, password: looked_at.append(name))
    monkeypatch.setattr(main.slow_down, "trying", main.slow_down.AT_ONCE)  # as if that many were being told they're wrong now
    refused = client.post("/auth/password", data={"name": "Ann", "password": "a guess"})
    assert refused.status_code == 429 and "Wait a few seconds" in refused.text
    assert client.get("/api/state", headers={"Authorization": "Basic " + base64.b64encode(b"Ann:a guess").decode()}).status_code == 401
    assert looked_at == []
    # The right one, and anyone who has signed in already, never has to wait for a place.
    assert client.post("/auth/password", data={"name": "admin", "password": "correct-horse-battery"}, follow_redirects=False).status_code == 303
    client.cookies.clear()


def test_guessing_at_your_own_password_is_slowed_down_too(client, monkeypatch):
    """Someone at a computer that was left signed in could otherwise try one after another."""
    from app import main
    waited = []

    async def wait(address, now=None):
        """Stands in for the waiting itself."""
        waited.append(address)
    monkeypatch.setattr(main.slow_down, "after_wrong", wait)
    main.users.add("Lee", "", "reader", "four-random-words-here", "admin")
    lee = main.users.by_password("Lee", "four-random-words-here")
    login = {"Authorization": "Basic " + base64.b64encode(b"Lee:four-random-words-here").decode()}
    try:
        change = {"old": "a guess", "new": "another-four-random-words"}
        assert client.put("/api/me/password", headers=login, json=change).status_code == 400 and len(waited) == 1
        monkeypatch.setattr(main.slow_down, "trying", main.slow_down.AT_ONCE)
        assert client.put("/api/me/password", headers=login, json={**change, "old": "four-random-words-here"}).status_code == 429
    finally:
        main.users.remove(lee["id"])


def test_a_password_changed_while_it_is_being_checked_does_not_count(tmp_path, monkeypatch):
    from app import users
    people = users.Users(tmp_path)
    lee = people.add("Lee", "", "reader", "four-random-words-here", "admin") and next(iter(people.people.values()))
    slow = users.matches

    def matches(password, kept):
        """The old password is right, but the new one is saved before the answer is back."""
        right = slow(password, kept)
        lee["password"] = "changed"
        people.save()
        return right
    monkeypatch.setattr(users, "matches", matches)
    assert people.by_password("Lee", "four-random-words-here") is None and people.checked_before("Lee", "four-random-words-here") is None


def test_a_place_is_given_back_whatever_happens():
    from app.users import SlowDown, TooManyTries
    slow = SlowDown()
    with pytest.raises(OSError):
        with slow.one_try():
            assert slow.trying == 1
            raise OSError
    assert slow.trying == 0
    slow.trying = slow.AT_ONCE
    with pytest.raises(TooManyTries):
        with slow.one_try():
            pass
    assert slow.trying == slow.AT_ONCE


# ------------------------------------------------------------------ what may run in a page
def test_nothing_but_box_beacons_own_scripts_may_run(client, auth):
    for path, headers in (("/", auth), ("/api/state", auth), ("/auth/signin", {}), ("/api/state", {})):
        policy = client.get(path, headers=headers).headers["content-security-policy"]
        scripts = re.search(r"script-src ([^;]+);", policy)[1]
        assert "unsafe" not in scripts and "*" not in policy and "object-src 'none'" in policy, path
    page = (STATIC / "index.html").read_text()
    assert re.findall(r"<script(?! src=\"/static/[a-z-]+\.js\"></script>)", page) == []  # one written into the page would no longer run


def test_the_one_script_on_the_sign_in_page_is_the_one_its_policy_names(client):
    reply = client.get("/auth/signin")
    script = re.search(r"<script>(.*?)</script>", reply.text)[1]
    assert f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'" in reply.headers["content-security-policy"]


def test_no_screen_uses_a_kind_of_code_the_policy_would_stop():
    """Code inside a page's HTML, such as onclick="...", doesn't run any more. Pressing things is listened for in the scripts."""
    for file in STATIC.glob("*.js"):
        text = file.read_text()
        assert not re.search(r"[\s\"'`]on(click|load|error|change|input|submit|key\w+|mouse\w+|focus|blur)=", text), file.name
        assert "eval(" not in text and "new Function" not in text and "javascript:" not in text, file.name


# ------------------------------------------------------------------ the line that installs an agent
@not_on_windows
@pytest.mark.parametrize("arrives, says, ends", [("print('ran')", "ran", 0), ("print('changed on the way')", NOT_OURS, 1), ("", "", 1)])
def test_a_program_changed_on_its_way_is_never_run(arrives, says, ends):
    line = checked_line("http://192.168.1.50:8080/api/enrol/linux", "123-456-789-012", fingerprint_of("print('ran')"))
    fetch, run = line.split(" | sudo ")
    assert fetch.startswith("curl -fsS -H 'X-Enrol-Code: 123-456-789-012' http://192.168.1.50:8080/")
    done = subprocess.run(["bash", "-c", run], input=arrives, capture_output=True, text=True)
    assert (done.stdout + done.stderr).strip() == says and done.returncode == ends


# ------------------------------------------------------------------ an agent that sends nonsense
REPORT = {
    "id": "odd", "name": "Odd one", "type": "linux", "hostname": "odd", "os": "Debian 13", "model": "Pi 5", "ip": "192.168.77.9", "uptime_s": 5000, "agent_version": "python 2.3.0", "can_update": True,
    "metrics": {"cpu_percent": 5, "mem_percent": 40, "temp_c": 40, "load1": 0.4}, "disks": [{"mount": "/", "percent": 40, "total_bytes": 10**12}], "issues": [{"name": "Reboot", "level": "warn", "detail": "x"}], "notes": ["a"],
    "info": {"MAC": "00:11:32:aa:bb:cc", "URL": "http://x", "Address": "192.168.77.9:80", "IP": "192.168.77.9"}, "neighbours": [{"ip": "192.168.77.3", "mac": "00:11:32:aa:bb:01", "name": "n"}],
    "updates": {"by": "apt", "count": 2, "security": 1, "looked": 1.0, "names": [{"name": "a", "new": "2"}]}, "restart_pending": True, "restart_reasons": ["x"],
    "containers": [{"name": "c", "image": "i", "state": "exited", "health": "", "since": 5, "restarts": 3, "exit": 1, "group": "g", "addresses": [{"ip": "192.168.77.8", "mac": "00:11:32:aa:bb:08"}], "ports": ["80"], "on_host": True}],
}
NONSENSE = [None, True, -1e300, 1e300, "http://[", "²", [], [None], [{}], {"a": None}]


def every_part(value, at=()):
    """Where each part of a report is: ("disks", 0, "mount")."""
    if at:
        yield at
    for key, inner in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield from every_part(inner, (*at, key))


def with_part(report, at, value):
    """A copy of a report with one part of it changed."""
    changed = copy.deepcopy(report)
    inside = changed
    for key in at[:-1]:
        inside = inside[key]
    inside[at[-1]] = value
    return changed


def what_everyone_sees(main):
    """Everything on every page, the wall screen included, as it's sent. Raises if any of it can't be made."""
    main.network.changed()
    rows, reports = main.classified(), main.every_report()
    state = main.state_payload()
    parts = [state, main.wall_payload(), main.wall_payload(tall=True), main.patches.view(rows, reports), main.containers.hosts_view(rows, reports), main.network.map_view(),
             main.scan_view(), main.device_types_view(), main.agents_view()]
    main.problems_now(time.time())
    return json.dumps(parts, allow_nan=False)


@pytest.mark.parametrize("kind", ["linux", "service"])  # "service" is what a web page being watched is: only one of those is expected to have an address
def test_one_agents_nonsense_does_not_stop_a_page_or_an_alert(client, kind):
    """One wrong value in an agent's list of updates once stopped the whole dashboard opening, for everyone."""
    from app import main
    try:
        for at in every_part(REPORT):
            if at == ("id",):
                continue
            for value in NONSENSE:
                reply = client.post("/api/agent/report", headers=TOKEN_HEADER, content=json.dumps(with_part({**REPORT, "type": kind}, at, value)))
                assert reply.status_code in (200, 400), (at, value)
                try:
                    what_everyone_sees(main)
                except Exception as problem:
                    pytest.fail(f"{'.'.join(map(str, at))} = {value!r} stopped the pages: {type(problem).__name__}: {problem}")
    finally:
        main.agent_reports.pop("odd", None)
        main.forget_everything("agent:odd")
        for address in [a for a in main.scan.macs if a.startswith("192.168.77.")]:
            del main.scan.macs[address]


def test_a_date_no_calendar_has_does_not_stop_the_updates_page(client):
    from app import main
    for looked in (-1e300, 1e300, "never", None, 0):
        odd = {**REPORT, "issues": [], "restart_pending": False, "updates": {"by": "apt", "count": 0, "looked": looked, "names": []}}
        assert client.post("/api/agent/report", headers=TOKEN_HEADER, content=json.dumps(odd)).status_code == 200
        row = next(r for r in main.patches.view(main.classified(), main.every_report())["rows"] if r["device"] == "agent:odd")
        assert row["title"] in ("Hasn't looked for updates yet", "Up to date")
    main.agent_reports.pop("odd", None)
    main.forget_everything("agent:odd")


def test_a_device_nobody_can_sort_does_not_stop_the_rest(client, monkeypatch, capsys):
    from app import main
    client.post("/api/agent/report", headers=TOKEN_HEADER, json=REPORT)
    real = main.sort_device

    def picky(device, choices):
        """Fails for one device only."""
        if device.id == "agent:odd":
            raise ValueError("nobody saw this coming")
        return real(device, choices)

    monkeypatch.setattr(main, "sort_device", picky)
    assert next(kind.type for device, kind, *_ in main.classified() if device.id == "agent:odd") == "other"
    assert "nobody saw this coming" in capsys.readouterr().out
    main.agent_reports.pop("odd", None)
    main.forget_everything("agent:odd")


def test_the_menu_does_without_a_number_rather_than_not_open(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main.patches, "view", lambda *_: 1 / 0)
    assert main.menu_counts(time.time())["security"] == 0


# ------------------------------------------------------------------ more than anyone could need
def test_agents_cannot_be_made_up_without_end(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "MAX_AGENTS", len(main.agent_reports) + 1)
    one, two = ({**REPORT, "id": name} for name in ("odd", "odder"))
    assert client.post("/api/agent/report", headers=TOKEN_HEADER, json=one).status_code == 200
    refused = client.post("/api/agent/report", headers=TOKEN_HEADER, json=two)
    assert refused.status_code == 403 and "Remove one" in refused.json()["detail"]
    assert client.post("/api/agent/report", headers=TOKEN_HEADER, json=one).status_code == 200  # one that's already here carries on
    main.agent_reports.pop("odd", None)
    main.forget_everything("agent:odd")


def test_graphs_cannot_be_made_up_without_end(tmp_path):
    from app.history import MAX_GRAPHS, History
    from app.models import Device, Gauge
    history = History(tmp_path, lambda: {"days": 30, "max_gb": 1, "daily": True, "daily_days": 365})
    for minute in range(MAX_GRAPHS + 50):
        history.record(Device(id="agent:odd", name="Odd", category="linux", source="agent", last_seen=time.time() - minute, gauges=[Gauge("CPU", 1), Gauge(f"Disk {minute}", 1)]))
    history.flush()
    labels = [row["label"] for row in history.labels("agent:odd")]
    assert len(labels) == MAX_GRAPHS and "CPU" in labels
    assert history.db.execute("SELECT COUNT(*) FROM readings WHERE series = ?", (history.series[("agent:odd", "CPU")],)).fetchone()[0] == MAX_GRAPHS + 50
    history.close()


def test_addresses_cannot_be_made_up_without_end(tmp_path, monkeypatch):
    import sqlite3

    from app import scan
    monkeypatch.setattr(scan, "MOST_KNOWN", 3)
    known = scan.NetworkScan(sqlite3.connect(tmp_path / "x.db"), lambda: {"networks": []})
    known.learn([{"ip": f"10.0.0.{n}", "mac": f"00:11:32:00:00:{n:02x}"} for n in range(1, 9)])
    known.learn([{"ip": "10.0.0.1", "mac": "00:11:32:00:00:ff"}])  # one that's known already can still change
    assert len(known.macs) == 3 and known.macs["10.0.0.1"] == "00:11:32:00:00:ff"


def test_a_printer_cannot_fill_the_page_or_the_memory():
    words, _ = ipp.in_words("x" * 60_000 + "-error")
    assert len(words) <= ipp.LONGEST_REASON
    squeezed = gzip.compress(b"\0" * 50_000_000)  # about 50 KB, which opens out to 50 MB
    asked = []

    def answer(request):
        """A printer that isn't one."""
        asked.append(request.headers["accept-encoding"])
        return httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Arriving(squeezed))

    async def ask():
        """One question."""
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return await ipp._post(client, "http://192.168.77.30:631/ipp/print", b"?")

    assert len(asyncio.run(ask())) <= len(squeezed) and asked == ["identity"]


# ------------------------------------------------------------------ odd things typed or sent by hand
@pytest.mark.parametrize("method, path, body, answer", [
    ("GET", "/api/events/99999999999999999999", None, 400), ("GET", "/api/issues/99999999999999999999", None, 400),
    ("PUT", "/api/scan", {"networks": True}, 400), ("PUT", "/api/scan", {"networks": 7}, 400), ("PUT", "/api/switch-finder/names", {"name": "x", "also": 1.5}, 200),
    ("PUT", "/api/signin/https", {"enabled": True, "addresses": 5}, 400), ("POST", "/api/switches", {"to": [], "ports": 8, "name": "Shed"}, 200), ("POST", "/api/switches", {"to": ["x"], "ports": 8, "name": "Shed"}, 400)])
def test_an_odd_request_is_answered_in_words(client, auth, method, path, body, answer):
    from app import main
    reply = client.request(method, path, headers=auth, json=body)
    assert reply.status_code == answer, reply.text
    if path == "/api/switches" and answer == 200:
        client.delete(f"/api/switches/{reply.json()['id']}", headers=auth)
    main.settings.values["switches"].update(snmp="", also=[])


def test_a_version_number_nobody_uses_does_not_stop_settings(client, auth):
    from app import main
    assert client.post("/api/updater/report", headers=TOKEN_HEADER, json={"latest": "v²", "state": "up_to_date"}).status_code == 200
    assert client.get("/api/settings", headers=auth).status_code == 200
    main.settings.values["updater"] = {}


def test_what_is_known_to_be_there_is_asked_first(tmp_path, monkeypatch):
    """On a big network only so many addresses are asked if they're a switch, so the ones with something at them come first."""
    import sqlite3

    from app import switch_finder
    from app.scan import NetworkScan
    from app.settings import Settings
    settings = Settings(tmp_path)
    settings.values["scan"]["networks"] = ["10.0.0.0/24"]
    known = NetworkScan(sqlite3.connect(tmp_path / "x.db"), lambda: settings.values["scan"])
    known.learn([{"ip": "192.168.1.9", "mac": "00:11:32:00:00:09"}, {"ip": "10.0.0.200", "mac": "00:11:32:00:00:0a"}])
    monkeypatch.setattr(switch_finder, "MOST", 5)
    assert switch_finder.SwitchFinder(settings, known).addresses() == ["10.0.0.200", "192.168.1.9", "10.0.0.1", "10.0.0.2", "10.0.0.3"]


@pytest.mark.parametrize("token, weak", [("change-me-to-a-long-random-string", True), ("testtoken", True), ("3f9c" * 16, False), ("", False)])
def test_a_token_anyone_could_look_up_is_pointed_out(client, auth, monkeypatch, token, weak):
    from app import main
    monkeypatch.setitem(main.cfg["agents"], "token", token)
    monkeypatch.setitem(main.secure.state, "address", "192.168.1.50:8080")
    assert client.get("/api/agents", headers=auth).json()["token_can_be_guessed"] is weak
    reply = client.post("/api/checks/linux", headers=auth, json={"name": "Door sign Pi"})
    assert (reply.status_code, "can be guessed" in reply.text) == ((400, True) if weak else (200, False) if token else (400, False))


def test_the_example_settings_have_no_password_or_token_in_them():
    """One that came with the code would be used by everyone who forgot to change it."""
    example = (STATIC.parent.parent / ".env.example").read_text()
    for name in ("UI_PASSWORD", "AGENT_TOKEN", "UNIFI_API_KEY", "HA_TOKEN", "QNAP_PASSWORD", "CLOUDFLARE_TUNNEL_TOKEN"):
        assert re.search(rf"(?m)^{name}=$", example), name


def test_a_saved_key_is_only_sent_to_the_address_it_was_saved_for(tmp_path):
    """Box Beacon never shows a saved key again. Putting in the address of another computer mustn't be a way to read one."""
    from app.settings import Settings
    s, token = Settings(tmp_path), "t" * 40
    s.set_homeassistant("http://192.168.1.101:8123", token)
    s.set_homeassistant("https://192.168.1.101")  # the same machine at another port: nothing to type again
    assert s.values["homeassistant"]["token"] == token
    with pytest.raises(ValueError, match="type the token again"):
        s.set_homeassistant("http://192.168.1.66:8123")
    s.set_unifi("https://192.168.1.5:11443", api_key="a-key")
    with pytest.raises(ValueError, match="type the key or password again"):
        s.set_unifi("https://192.168.1.66:11443")
    s.set_unifi("https://192.168.1.5", username="box", password="a password")
    s.set_unifi("https://192.168.1.5:443", username="box")
    with pytest.raises(ValueError, match="type the key or password again"):
        s.set_unifi("https://192.168.1.66", username="box")
    s.set_qnaps("box", "a password", [{"address": "192.168.1.31"}, {"address": "192.168.1.32"}])
    s.set_qnaps("box", "", [{"address": "192.168.1.32", "name": "Stock NAS"}])
    with pytest.raises(ValueError, match="type the QNAP password again"):
        s.set_qnaps("box", "", [{"address": "192.168.1.32"}, {"address": "192.168.1.66"}])
    assert [d["host"] for d in s.values["qnap"]["devices"]] == ["192.168.1.32"] and s.values["qnap"]["password"] == "a password"
    assert "192.168.1.66" not in (tmp_path / "settings.json").read_text()
