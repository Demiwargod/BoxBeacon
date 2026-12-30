"""
What happens when something odd comes in, or something goes wrong.

Every line of Box Beacon was read for version 2, and each test here stands for a
fault that was found: a number that isn't one, a full disk, a file cut short by
a power cut, a name with an emoji in it. None of them may take the dashboard
down, stop the alerts or lose anyone's settings.

What it needs: `client` and `auth` from conftest.py. Everything else is made up here.
"""

import asyncio
import json
import sqlite3
import time

import httpx
import pytest

from app import cloud_common, files, thresholds
from app.config import DEFAULTS, load_config
from app.models import Check, Device, Gauge, Status, natural_key
from tests.conftest import TOKEN_HEADER, not_on_windows

NOW = 1_800_000_000.0


def report(client, **parts):
    """Send a report from an agent called odd-one."""
    return client.post("/api/agent/report", headers=TOKEN_HEADER, json={"id": "odd-one", "type": "linux", **parts})


@pytest.fixture
def tidy_up(client, auth):
    """Forget the agent called odd-one afterwards."""
    yield
    client.delete("/api/devices/agent:odd-one", headers=auth)


# ------------------------------------------------------------------ what agents send
def test_numbers_that_are_not_numbers_are_refused_at_the_door(client, auth):
    """NaN is allowed by Python's JSON but not by browsers': one of these stopped every page from opening."""
    for word in ("NaN", "Infinity", "-Infinity"):
        answer = client.post("/api/agent/report", headers={**TOKEN_HEADER, "Content-Type": "application/json"},
                             content=f'{{"id": "odd-one", "metrics": {{"cpu_percent": {word}}}}}')
        assert answer.status_code == 400 and word in answer.json()["detail"]
    assert client.get("/api/state", headers=auth).status_code == 200


@pytest.mark.parametrize("value, wanted", [(7, 7.0), ("7.5", 7.5), (None, None), (True, None), ("", None), ("hot", None), (float("nan"), None), (float("inf"), None), ([1], None)])
def test_only_real_numbers_count(value, wanted):
    assert thresholds.number(value) == wanted


@pytest.mark.parametrize("parts", [{"metrics": "fine"}, {"disks": {"mount": "/"}}, {"disks": ["/", None, 7]}, {"issues": 7}, {"info": ["a"]}, {"notes": "a note"},
                                   {"metrics": {"cpu_percent": {"a": 1}}}, {"neighbours": "none"}, {"uptime_s": "ages"}, {"type": ["pi"]}, {"name": None}])
def test_a_report_in_an_odd_shape_costs_only_the_odd_part(client, auth, tidy_up, parts):
    assert report(client, **{"metrics": {"mem_percent": 40}, **parts}).status_code == 200
    assert client.get("/api/state", headers=auth).status_code == 200


@pytest.mark.parametrize("parts", [{"cpu": 7}, {"memory": []}, {"volumes": {"C": 1}}, {"disks": [None, "SSD"]}, {"battery": "full"}, {"network": "up"},
                                   {"restart_pending": True, "restart_reasons": "Windows Update"}, {"gpus": "one"}, {"uptime_s": float("inf")}])
def test_the_same_for_a_pc(parts):
    from app.hardware import build_pc_device
    device = build_pc_device({"id": "pc-1", "name": "PC"}, {"os": "Windows 11", "memory": {"used_percent": 40}, **parts}, NOW, DEFAULTS, now=NOW + 5)
    json.dumps(device.to_dict(), allow_nan=False)  # what the page is made of must be something a browser can read
    if "restart_reasons" in parts:
        assert any("Windows Update" in check.detail for check in device.checks)


def test_a_token_with_an_accent_is_just_a_wrong_one(client):
    assert client.post("/api/agent/report", headers={"Authorization": "Bearer café".encode()}, json={"id": "x"}).status_code == 401


def test_a_name_with_a_small_two_in_it_can_be_sorted():
    """"5²" looks like a number to some of Python and not to the rest, and that took the whole dashboard down."""
    assert sorted(["Room 10", "Room 5²", "Room 5"], key=natural_key)[0] == "Room 5"


def test_too_much_is_refused_even_when_it_does_not_say_how_much():
    """Something sent in pieces doesn't have to give its size first."""
    from fastapi import FastAPI, Request
    from app.incoming import json_object
    small, asked = FastAPI(), []

    @small.post("/")
    async def route(request: Request):
        """Takes 100 bytes at most."""
        return await json_object(request, 100)

    async def pieces():
        """Never-ending."""
        for _ in range(1000):
            asked.append(1)
            yield b"x" * 50

    async def send():
        """Send it."""
        async with httpx.AsyncClient(transport=httpx.ASGITransport(small), base_url="http://test") as web:
            return await web.post("/", content=pieces())

    assert asyncio.run(send()).status_code == 413 and len(asked) < 10


# ------------------------------------------------------------------ the background jobs
def test_half_a_character_is_kept_as_a_question_mark():
    """An emoji is sent as two halves, and one half can come by itself. The database couldn't keep it, so the change was lost."""
    from app.incoming import _whole_letters
    assert _whole_letters({"name": "Desk \ud83d", "list": ["\ud800", 1, None]}) == {"name": "Desk ?", "list": ["?", 1, None]}
    fine = {"name": "Désk 🖥️ 桌", "n": 1.5}
    assert _whole_letters(fine) is fine


def run_for(seconds: float, forever) -> None:
    """Let one of the never-ending background jobs run for a moment."""
    async def moment():
        """Start it, wait, stop it."""
        task = asyncio.create_task(forever)
        await asyncio.sleep(seconds)
        assert not task.done(), "it stopped by itself"
        task.cancel()

    asyncio.run(moment())


def test_nothing_can_stop_the_alerts(monkeypatch):
    """The part that looks for issues must run whatever happens to the others."""
    from app import main
    ran = []

    def falls_over():
        """What a surprise looks like."""
        raise RuntimeError("a surprise")

    monkeypatch.setattr(main, "look_at_agents", falls_over)
    monkeypatch.setattr(main, "record_areas", falls_over)
    monkeypatch.setattr(main, "look_for_issues", lambda: ran.append("issues"))
    run_for(0.1, main.watchdog())
    assert "issues" in ran  # and not "once": the server another test has running does this too, and may do it in the same moment


def test_a_saved_report_that_makes_no_sense_does_not_stop_box_beacon_starting(monkeypatch, capsys):
    from app import main
    monkeypatch.setattr(main.store, "load_reports", lambda: [("agent:half", ["not", "a", "report"], NOW), ("agent:whole", {"metrics": {}}, NOW)])
    main.bring_back_agents()
    assert "agent:whole" in main.store.devices and "agent:half" not in main.store.devices and "agent:half" in capsys.readouterr().out
    main.agent_reports.pop("whole")
    main.store.remove("agent:whole")


def test_a_collector_carries_on_when_its_answer_cannot_be_kept(monkeypatch):
    from app import main
    goes = []

    async def full(_):
        """A full disk."""
        goes.append(1)
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(main, "collect_from", full)
    run_for(1.2, main.run_collector(type("Collector", (), {"source": "unifi", "interval": 0.05})()))
    assert len(goes) > 1


# ------------------------------------------------------------------ files
def test_a_file_cut_short_is_kept_aside_and_everything_starts(tmp_path, capsys):
    from app.settings import Settings
    (tmp_path / "settings.json").write_text('{"auto_update": fal')
    settings = Settings(tmp_path)
    assert settings.values["auto_update"] is True
    assert (tmp_path / "settings.json.damaged").read_text() == '{"auto_update": fal' and "can't be read" in capsys.readouterr().out


@not_on_windows  # where it's up to the folder, and that's closed before anything is in it
def test_secrets_are_never_readable_by_others_even_for_a_moment(tmp_path, monkeypatch):
    seen = []
    real = files.os.fsync
    monkeypatch.setattr(files.os, "fsync", lambda number: seen.append(files.os.fstat(number).st_mode & 0o777) or real(number))
    files.write_private(tmp_path / "secret.json", "{}")
    assert seen == [0o600] and (tmp_path / "secret.json").stat().st_mode & 0o777 == 0o600 and len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("text", ["", "agents:\n", "agents:\nthresholds:\n  cpu_percent:\n", "agents: {stale_minutes: soon}\nthresholds: {cpu_percent: hot, disk_percent: [90]}\n"])
def test_a_half_written_config_still_starts(tmp_path, text):
    (tmp_path / "config.yaml").write_text(text)
    cfg = load_config(tmp_path / "config.yaml")
    assert cfg["agents"]["stale_minutes"] == DEFAULTS["agents"]["stale_minutes"] and cfg["thresholds"] == DEFAULTS["thresholds"]
    cfg["thresholds"]["cpu_percent"][0] = 1  # and changing it never changes the built-in ones
    assert load_config(tmp_path / "config.yaml")["thresholds"]["cpu_percent"] == DEFAULTS["thresholds"]["cpu_percent"] != [1, DEFAULTS["thresholds"]["cpu_percent"][1]]


def test_a_config_that_is_not_yaml_says_where(tmp_path):
    (tmp_path / "config.yaml").write_text("agents:\n  stale_minutes: 5\n thresholds: {\n")
    with pytest.raises(SystemExit, match="config.yaml"):
        load_config(tmp_path / "config.yaml")


# ------------------------------------------------------------------ the history
@pytest.fixture
def history(tmp_path):
    """An empty history."""
    from app.history import History
    kept = History(tmp_path, lambda: {"days": 30, "max_gb": 30, "daily": True, "daily_days": 365})
    yield kept
    kept.close()


def pi(value: float, when: float) -> Device:
    """A device with one reading."""
    return Device(id="agent:pi", name="Pi", category="pi", source="agent", gauges=[Gauge("CPU", value)], last_seen=when)


def test_readings_wait_when_the_disk_is_full_and_none_is_lost(history):
    now, real = time.time(), history.db

    class Full:
        """A database whose disk is full."""

        def __getattr__(self, name):
            """Everything but writing works."""
            return getattr(real, name)

        def executemany(self, *_):
            """No room."""
            raise sqlite3.OperationalError("database or disk is full")

    history.record(pi(5, now - 60))
    history.db = Full()
    with pytest.raises(sqlite3.OperationalError):
        history.flush()
    history.record(pi(6, now))
    assert [v for _, v in history.graph("agent:pi", "CPU", "day", now)] == []  # the page still opens, with what there is
    history.db = real
    assert history.flush() == 2


def test_the_history_gives_its_space_back(history):
    """Clearing readings didn't make the file smaller, so the limit in Settings meant nothing."""
    import random
    now = time.time()
    number = history._series_for("agent:pi", "CPU", "%", 100)
    history.db.executemany("INSERT INTO readings VALUES (?,?,?)", ((number, int(now - 60 * 86400 + n * 30), random.random()) for n in range(150_000)))
    history.db.commit()
    before = history.size()
    history.tidy(now)
    assert history.size() < before / 2


# ------------------------------------------------------------------ email
def test_one_email_nobody_can_send_does_not_hold_up_the_rest():
    from app.outbox import Outbox
    sent = []

    async def sender(_conf, to, subject, _text, _html):
        """Falls over at one of them."""
        if subject == "odd":
            raise ValueError("Header values may not contain linefeed")
        sent.append(to)

    outbox = Outbox(sqlite3.connect(":memory:"), lambda: {"enabled": True}, sender)
    outbox.add([("a@example.com", "odd", "", ""), ("b@example.com", "fine", "", "")], NOW)
    assert asyncio.run(outbox.send_due(NOW)) == 1 and sent == ["b@example.com"]
    assert outbox.status()["waiting"] == 1


def test_a_subject_is_always_one_line():
    from app.issues import Alert
    from app.mailer import write
    issue = {"id": 1, "device_id": "a", "device_name": "Office\r\nBcc: everyone@example.com", "level": "down", "check_name": "Ping", "detail": "", "opened": NOW, "closed": None}
    subject, _, _ = write([Alert("new", issue)], lambda _: "", "", NOW)
    assert "\n" not in subject and "\r" not in subject


def test_old_news_is_never_emailed():
    from app.outbox import Outbox
    sent = []

    async def sender(_conf, to, *_):
        """Works."""
        sent.append(to)

    conf = {"enabled": False}
    outbox = Outbox(sqlite3.connect(":memory:"), lambda: conf, sender)
    outbox.add([("a@example.com", "Down: switch", "", "")], NOW)
    conf["enabled"] = True
    asyncio.run(outbox.send_due(NOW + 2 * 86400))
    assert sent == [] and outbox.status()["waiting"] == 0


# ------------------------------------------------------------------ issues and maintenance
def test_someone_told_it_was_down_is_told_it_is_back():
    """A switch says "Getting ready" for a minute before it's back. People who only want to hear about things going down must hear the end of it too."""
    from app.issues import Issues, Problem
    issues, alerts = Issues(sqlite3.connect(":memory:")), []
    wrong = lambda level: [Problem("sw", "Switch", "network", "State", "", level)]  # noqa: E731
    for minute, problems in enumerate([wrong("down")] * 5 + [wrong("warn")] * 2 + [[]] * 5):
        alerts += issues.sync(problems, set(), {"sw"}, NOW + minute * 60)
    assert [(a.kind, a.issue["level"]) for a in alerts] == [("new", "down"), ("back", "down")]


def test_a_device_that_comes_and_goes_does_not_close_its_own_issue():
    from app.issues import MISSING_SECONDS, Issues, Problem
    issues, now = Issues(sqlite3.connect(":memory:")), NOW
    wrong = [Problem("pi", "Pi", "hardware", "Disk", "", "crit")]
    for step in range(6):
        issues.sync(wrong, set(), {"pi"}, now := now + 60)
    for _ in range(10):  # gone for a moment, back for a moment, over and over
        issues.sync([], set(), set(), now := now + MISSING_SECONDS / 4)
        issues.sync(wrong, set(), {"pi"}, now := now + 60)
    assert [i["status"] for i in issues.listing(now)] == ["open"]


def test_maintenance_that_has_already_been_is_pointed_out():
    from app.maintenance import check_window
    midday = time.mktime((2026, 12, 23, 12, 0, 0, 0, 0, -1))
    window = {"name": "Reboot", "start": "01:00", "end": "02:00", "repeat": "once", "targets": [{"kind": "all"}, 7, None]}
    with pytest.raises(ValueError, match="already gone by"):
        check_window({**window, "date": "2026-12-23"}, {}, midday)
    with pytest.raises(ValueError, match="year"):
        check_window({**window, "date": "0226-12-24"}, {}, midday)
    assert check_window({**window, "date": "2026-12-24"}, {}, midday)["targets"] == [{"kind": "all", "id": ""}]
    assert check_window({**window, "date": "2026-12-23", "start": "23:00", "end": "01:00"}, {}, midday)["date"] == "2026-12-23"


# ------------------------------------------------------------------ people
def test_a_damaged_list_of_people_lets_nobody_in_as_an_admin(tmp_path):
    """It used to look as if there were no users at all, and then everyone is an admin."""
    from app.users import Users
    (tmp_path / "users.json").write_text('{"people": [')
    users = Users(tmp_path)
    assert users.damaged and users.switched_on
    assert users.role_for_email("someone@example.com") is None and users.by_password("Ann", "three-random-words") is None


def test_an_unknown_name_takes_as_long_as_a_wrong_password(tmp_path):
    """Otherwise a stopwatch says which names exist."""
    from app.users import Users
    users = Users(tmp_path)
    users.add("Ann", "", "admin", "three-random-words")

    def takes(name):
        """The quickest of a few goes, which is the fairest measure."""
        times = []
        for _ in range(3):
            began = time.perf_counter()
            assert users.by_password(name, "wrong") is None
            times.append(time.perf_counter() - began)
        return min(times)

    assert 0.4 < takes("Nobody") / takes("Ann") < 2.5


def test_a_new_password_in_the_env_file_signs_the_old_one_out(tmp_path):
    from app.users import MAIN_ADMIN, SavedSessions
    before = SavedSessions(tmp_path, "admin\nold")
    mine, hers = before.open(MAIN_ADMIN, True)[0], before.open("u-ann", True)[0]
    assert SavedSessions(tmp_path, "admin\nold").who(mine) == MAIN_ADMIN
    after = SavedSessions(tmp_path, "admin\nnew")
    assert after.who(mine) is None and after.who(hers) == "u-ann"


def test_guessing_from_many_addresses_is_slow_too(monkeypatch):
    from app import users
    waits = []

    async def note(seconds):
        """Don't really wait."""
        waits.append(seconds)

    monkeypatch.setattr(users, "asyncio", type("Pretend", (), {"sleep": staticmethod(note)}))  # only for users.py: the app is running too
    slow = users.SlowDown()

    async def guess():
        """2,000 guesses, each claiming to be somewhere else."""
        for n in range(2000):
            await slow.after_wrong(f"10.0.{n // 250}.{n % 250}", NOW)

    asyncio.run(guess())
    assert waits[0] < 1 and waits[-1] == 5.0 and len(slow.wrong) <= slow.MOST


def test_seeing_someone_never_fails_on_a_full_disk(tmp_path, monkeypatch):
    from app.users import Users
    users = Users(tmp_path)
    ann = users.add("Ann", "", "admin", "three-random-words")
    monkeypatch.setattr(users, "save", lambda: (_ for _ in ()).throw(OSError("No space left on device")))
    users.seen(ann["id"], "password", NOW)




def test_changing_your_own_password_keeps_this_browser_signed_in(client, auth):
    """Everywhere else is signed out, but not the browser it was done from."""
    from fastapi.testclient import TestClient

    from app.main import app, users
    first, second = "three-random-words", "four-more-random-words"
    ann = client.post("/api/users", headers=auth, json={"name": "Ann", "email": "", "role": "admin", "password": first}).json()
    number = next(p["id"] for p in ann["people"] if p["name"] == "Ann")
    here, elsewhere = TestClient(app), TestClient(app)  # two browsers, neither starting the app again
    for browser in (here, elsewhere):
        assert browser.post("/auth/password", data={"name": "Ann", "password": first}, follow_redirects=False).status_code == 303
    assert here.put(f"/api/users/{number}", json={"name": "Ann", "email": "", "role": "admin", "password": second}).status_code == 200
    assert here.get("/api/state").status_code == 200 and elsewhere.get("/api/state").status_code == 401
    users.remove(number)


# ------------------------------------------------------------------ settings
def test_an_address_never_holds_a_password():
    """Addresses are shown on the page and written in the backup."""
    from app.settings import check_web_address
    with pytest.raises(ValueError, match="Leave the username and password out"):
        check_web_address("https://admin:secret@192.168.1.5", "https://192.168.1.5")


def test_the_updaters_times_are_only_ever_numbers(tmp_path):
    from app.settings import Settings
    settings = Settings(tmp_path)
    settings.record_report({"state": "updating", "step": float("inf"), "steps": 4, "started_at": "now"})
    assert "step" not in settings.values["updater"] and settings.values["updater"]["steps"] == 4.0
    json.loads((tmp_path / "settings.json").read_text(), parse_constant=pytest.fail)


def test_what_a_device_was_connected_through_is_forgotten_with_it(tmp_path):
    from app.settings import Settings
    settings = Settings(tmp_path)
    settings.set_behind("agent:nas", "unifi:switch", {"unifi:switch", "agent:nas"})
    settings.set_behind("agent:pi", "agent:nas", {"agent:pi", "agent:nas"})
    settings.forget_behind("agent:nas")
    assert settings.values["behind"]["set"] == {}


def test_a_parent_that_has_gone_is_not_shown_as_one(client, auth, tidy_up):
    from app import main
    report(client)
    main.settings.values["behind"]["set"]["agent:odd-one"] = "unifi:gone"
    page = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == "agent:odd-one")
    main.settings.values["behind"]["set"].pop("agent:odd-one")
    assert page["behind"] == ""


# ------------------------------------------------------------------ the agent list
def test_the_list_of_pcs_is_not_written_every_minute(tmp_path, monkeypatch):
    """A hundred PCs reporting every minute would wear an SD card out."""
    from app.secure_agents import SecureAgents
    agents, writes = SecureAgents(tmp_path), []
    agents.set_up()
    agents.set_address("192.168.1.50:8080")
    pc, _ = agents.add_pc("Office PC")
    monkeypatch.setattr(agents, "_write", lambda *_: writes.append(1))
    for _ in range(50):
        agents.record_report(pc, {"hostname": "OFFICE", "os": "Windows 11", "ip": "192.168.1.9"}, time.time())
    assert len(writes) == 1  # what it's called was news, once
    agents.record_report(pc, {"hostname": "OFFICE", "os": "Windows 11", "ip": "192.168.1.10"}, time.time())
    assert len(writes) == 2 and pc["last_report"]


# ------------------------------------------------------------------ what browsers are told
def test_nobody_elses_page_may_hold_the_dashboard(client, auth):
    for path in ("/", "/api/state", "/auth/signin", "/static/app.js"):
        headers = client.get(path, headers=auth).headers
        assert headers["x-frame-options"] in ("SAMEORIGIN", "DENY"), path  # the sign-in page isn't even shown inside its own
        assert (headers["x-content-type-options"], headers["referrer-policy"]) == ("nosniff", "same-origin"), path


def test_the_sign_in_page_says_what_it_is(client):
    """For whoever opens it, and for the filters that sort websites into kinds. Search engines are asked to leave it out."""
    page = client.get("/auth/signin").text
    assert '<meta name="description" content="Box Beacon watches' in page and "Demi War Gods Software" in page and '<meta name="robots" content="noindex">' in page


def test_the_screens_are_sent_squeezed(client, auth):
    for n in range(12):
        report(client, id=f"many-{n}", os="Debian GNU/Linux 12 (bookworm)", metrics={"cpu_percent": 5, "mem_percent": 40}, disks=[{"mount": "/", "percent": 30}])
    answer = client.get("/api/state", headers={**auth, "Accept-Encoding": "gzip"})
    assert answer.headers["content-encoding"] == "gzip" and int(answer.headers.get("content-length", 0)) < len(answer.content) / 4
    for n in range(12):
        client.delete(f"/api/devices/agent:many-{n}", headers=auth)


# ------------------------------------------------------------------ simple checks and Home Assistant
def test_a_page_that_never_ends_does_not_hold_up_the_checks():
    """A camera's address sends pictures for ever, and Box Beacon used to wait for all of them."""
    from app.collectors.ping import PingCollector
    sent = []

    class ForEver(httpx.AsyncByteStream):
        """Picture after picture."""

        async def __aiter__(self):
            """Without end."""
            while True:
                sent.append(1)
                yield b"x" * 1000
                await asyncio.sleep(0.01)

    collector = PingCollector({"name": "Checks", "targets": [{"name": "Camera", "url": "http://camera/live"}]}, DEFAULTS)
    collector.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=ForEver())))
    device = asyncio.run(asyncio.wait_for(collector.collect(), 5))[0]
    assert device.status == Status.OK and len(sent) < 5


@pytest.mark.parametrize("problem, words", [
    (asyncio.TimeoutError(), "No answer in time"), (httpx.ConnectTimeout(""), "No answer in time"), (httpx.ReadTimeout(""), "No answer in time"),
    (httpx.ConnectError("[Errno 111] Connection refused"), "refused"), (httpx.ConnectError("[Errno -2] Name or service not known"), "Host name not found"),
    (httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), "TLS certificate problem"), (httpx.RemoteProtocolError("Server disconnected"), "hung up")])
def test_problems_are_told_in_words(problem, words):
    from app.collectors.base import friendly_error
    assert words in friendly_error(problem)


def test_a_check_can_be_stopped_from_its_own_page_but_a_website_cannot():
    """Websites come from the Certificates screen, and are taken off there."""
    from app.collectors.watched import WatchedCollector
    collector = WatchedCollector([{"id": "1", "name": "Printer", "url": "http://printer"}], [{"id": "2", "name": "Shop", "host": "shop.example", "port": 443}],
                                 lambda _: ("ok", "71 days"), DEFAULTS)
    collector.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    printer, shop = asyncio.run(collector.collect())
    assert printer.removable is True and shop.removable is False and Check("Certificate", Status.OK, "71 days") in shop.checks


ENTITIES = [{"entity_id": "light.hall", "state": "on"}, {"entity_id": "update.core", "state": "off"}]
LINE = "2026-12-23 12:00:00.123 ERROR (MainThread) [homeassistant.components.mqtt] Can't connect"


def home_assistant(answers: dict) -> Device:
    """What the Home Assistant card shows when these addresses answer like this."""
    from app.collectors.homeassistant import HomeAssistantCollector

    def answer(request):
        """One address."""
        if request.url.path == "/api/config":
            return httpx.Response(200, json={"version": "2026.12.1", "state": "RUNNING", "time_zone": "UTC", "location_name": "Office"})
        if request.url.path == "/api/states":
            return httpx.Response(200, json=ENTITIES)
        code, text = answers.get(request.url.path, (404, ""))
        return httpx.Response(code, text=text)

    collector = HomeAssistantCollector({"name": "Home Assistant", "url": "http://ha:8123", "token": "t", "error_window_minutes": 60 * 24 * 365 * 5}, DEFAULTS)
    collector.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return asyncio.run(collector.collect())[0]


@pytest.mark.parametrize("answers, status, words", [
    ({"/api/error_log": (200, LINE)}, None, "1 in the last"),                                      # in a container
    ({"/api/hassio/core/logs": (200, f"\x1b[31m{LINE}\x1b[0m")}, None, "1 in the last"),           # Home Assistant OS, with its colours
    ({"/api/error_log": (401, "")}, Status.UNKNOWN, "administrator"),                              # the token isn't an admin's
])
def test_home_assistants_log_is_found_wherever_it_is(answers, status, words):
    check = next(c for c in home_assistant(answers).checks if c.name == "Log errors")
    assert words in check.detail and (status is None or check.status == status)


def test_a_home_assistant_without_a_log_is_still_fine():
    """It used to turn the whole card grey."""
    device = home_assistant({})
    assert not any(c.name == "Log errors" for c in device.checks) and "doesn't share its log" in device.info["Log"] and device.status == Status.OK


# ------------------------------------------------------------------ the clouds
def test_when_one_question_fails_the_others_are_stopped():
    stopped = []

    async def slow():
        """Would take a minute."""
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stopped.append(1)
            raise

    async def fails():
        """Says no."""
        await asyncio.sleep(0)
        raise cloud_common.CloudProblem("no")

    with pytest.raises(cloud_common.CloudProblem):
        asyncio.run(cloud_common.all_of([slow(), fails(), slow()]))
    assert stopped == [1, 1]
