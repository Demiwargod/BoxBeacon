"""
The trial, the licence key, what the free edition leaves out, and which devices are watched.

The licence service is a pretend one here: nothing in these tests goes to the internet.
"""

import asyncio
import json
import sqlite3
import time

import httpx
import pytest

from app import main
from app.allowance import DAY, Allowance
from app.editions import FEATURES, FREE_DEVICES, ROUTES, needed_for
from app.licence import AWAY_DAYS, CLOCK_IS_WRONG, TRIAL_DAYS, Licence, LicenceProblem, OutOfReach
from app.models import Check, Device, Gauge, Status
from app.settings import Settings
from app.store import Store
from app.timing import stage

NOW = CLOCK_IS_WRONG + 100 * DAY
KEY = "BB-1C285B2D-6CE6-4BC7"


class Service:
    """A pretend licence service. `says` is its next answer, or an exception. It remembers what it was asked."""

    def __init__(self, **says):
        self.says, self.asked = {"answer": "yes", "seat": "seat-1", "plan": "Small business", "devices": 30, **says}, []

    async def __call__(self, what, body):
        self.asked.append((what, body))
        if isinstance(self.says, Exception):
            raise self.says
        return self.says


def a_licence(tmp_path, service=None, **kept):
    """A licence with its own settings, and a pretend service."""
    settings = Settings(tmp_path)
    settings.values["licence"].update(kept)
    return Licence(settings, service or Service())


def run(job):
    """Wait for something that takes time."""
    return asyncio.run(job)


# ------------------------------------------------------------------ the trial
def test_everyone_starts_with_a_trial_of_everything(tmp_path):
    licence = a_licence(tmp_path)
    licence.begin(NOW)
    plan = licence.plan(NOW + 29 * DAY)
    assert plan.kind == "trial" and plan.devices is None and all(plan.has(feature) for feature in FEATURES)
    assert licence.view(NOW)["days_left"] == TRIAL_DAYS and licence.view(NOW + 29.5 * DAY)["days_left"] == 1
    after = licence.plan(NOW + TRIAL_DAYS * DAY + 1)
    assert after.kind == "free" and after.devices == FREE_DEVICES == 10 and not any(after.has(feature) for feature in FEATURES)


def test_a_restart_does_not_start_the_trial_again(tmp_path):
    a_licence(tmp_path).begin(NOW)
    again = a_licence(tmp_path)
    again.begin(NOW + 20 * DAY)
    assert again.kept["trial_from"] == NOW and again.view(NOW + 20 * DAY)["days_left"] == 10


def test_a_clock_that_is_plainly_wrong_takes_nothing_away(tmp_path):
    """A Raspberry Pi has no battery for its clock, so until it's online it can think it's years ago."""
    licence = a_licence(tmp_path)
    licence.begin(1000.0)
    assert licence.kept["trial_from"] == 0 and licence.plan(1000.0).kind == "trial"
    licence.begin(NOW)
    assert licence.plan(1000.0).kind == "trial" and licence.plan(NOW + 31 * DAY).kind == "free"


# ------------------------------------------------------------------ the key
def test_a_key_covers_what_the_service_says(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service, trial_from=NOW - 60 * DAY)
    assert licence.plan(NOW).kind == "free"
    run(licence.use(f"  {KEY[:8]}\n{KEY[8:]} ", NOW))  # copied from an email, over two lines
    plan = licence.plan(NOW)
    assert (plan.kind, plan.name, plan.devices) == ("paid", "Small business", 30) and plan.has("alerts")
    what, sent = service.asked[0]
    assert what == "start" and sent == {"key": KEY, "name": f"Box Beacon {licence.kept['id']}"}, "nothing else may be sent"
    assert KEY not in json.dumps(licence.view(NOW)) and licence.view(NOW)["key"] == KEY[-4:]
    service.says = {"answer": "yes", "seat": "seat-1", "plan": "Unlimited", "devices": None}
    run(licence.look(NOW + DAY + 1))
    assert licence.plan(NOW + DAY + 1).devices is None and licence.plan(NOW + DAY + 1).name == "Unlimited"


@pytest.mark.parametrize("devices", [0, -5, "lots", True, 2.5])
def test_a_number_of_devices_that_makes_no_sense_is_no_limit(tmp_path, devices):
    licence = a_licence(tmp_path, Service(devices=devices))
    run(licence.use(KEY, NOW))
    assert licence.plan(NOW).devices is None


@pytest.mark.parametrize("why, words", [("unknown", "isn't a key we know"), ("ended", "has ended"), ("in-use", "Another Box Beacon"), ("nonsense", "isn't a key we know")])
def test_a_key_that_is_refused_changes_nothing_and_says_why(tmp_path, why, words):
    licence = a_licence(tmp_path, Service(answer="no", why=why), trial_from=NOW)
    with pytest.raises(LicenceProblem, match=words):
        run(licence.use(KEY, NOW))
    assert licence.kept["key"] == "" and licence.plan(NOW).kind == "trial"


def test_something_that_is_not_a_key_is_never_sent(tmp_path):
    service = Service()
    for typed in ("", None, "short", "a key with <b>", "x" * 500):
        with pytest.raises(LicenceProblem):
            run(a_licence(tmp_path, service).use(typed, NOW))
    assert not service.asked


def test_it_carries_on_for_25_days_when_the_service_cannot_be_reached(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service, trial_from=NOW - 60 * DAY)
    run(licence.use(KEY, NOW))
    service.says, asked = OutOfReach("ConnectError"), len(service.asked)
    run(licence.look(NOW + 1000))
    assert len(service.asked) == asked, "it's asked once a day"
    run(licence.look(NOW + DAY))
    run(licence.look(NOW + DAY + 60))
    assert len(service.asked) == asked + 1, "and then once an hour"
    run(licence.look(NOW + DAY + 3601))
    assert len(service.asked) == asked + 2
    last = NOW + AWAY_DAYS * DAY
    assert licence.plan(last - 60).kind == "paid" and licence.plan(last - 60).until == last
    assert licence.plan(last + 60).kind == "free"
    service.says = Service().says
    run(licence.look(last + 7200))
    assert licence.plan(last + 7200).kind == "paid" and licence.problem == "", "it comes back by itself"


def test_a_licence_that_ends_stops_at_once_and_one_that_is_put_right_comes_back(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service, trial_from=NOW - 60 * DAY)
    run(licence.use(KEY, NOW))
    service.says = {"answer": "no", "why": "ended"}
    run(licence.look(NOW + DAY))
    assert licence.plan(NOW + DAY).kind == "free" and licence.kept["ended"] == "ended" and licence.kept["key"] == KEY
    service.says = Service().says
    run(licence.look(NOW + 2 * DAY + 1))
    assert licence.plan(NOW + 2 * DAY + 1).kind == "paid"


def test_a_licence_that_ends_during_the_trial_leaves_the_trial(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service, trial_from=NOW)
    run(licence.use(KEY, NOW))
    service.says = {"answer": "no", "why": "ended"}
    run(licence.look(NOW + DAY))
    assert licence.plan(NOW + DAY).kind == "trial"


def test_a_new_key_lets_the_old_one_go(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service)
    run(licence.use(KEY, NOW))
    run(licence.use(KEY + "-NEW", NOW))
    assert service.asked[-1] == ("stop", {"key": KEY, "seat": "seat-1"}) and licence.kept["key"] == KEY + "-NEW"
    run(licence.use(KEY + "-NEW", NOW))  # the same one again only checks it, and doesn't take another place
    assert service.asked[-1][0] == "check"


def test_a_key_is_only_let_go_once_the_service_knows(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service)
    run(licence.use(KEY, NOW))
    service.says = OutOfReach("ConnectError")
    with pytest.raises(LicenceProblem, match="Nothing has changed"):
        run(licence.let_go())
    assert licence.kept["key"] == KEY
    service.says = {"answer": "yes"}
    run(licence.let_go())
    assert licence.kept["key"] == licence.kept["seat"] == "" and licence.kept["devices"] is None


@pytest.mark.parametrize("answer", ["<html>Not found</html>", "[]", '{"detail": "no"}', '{"answer": "maybe"}', "null"])
def test_only_a_real_answer_counts(monkeypatch, answer):
    """A page that isn't there yet, or a hotel's sign-in page, must never look like a licence that has ended."""
    from app import licence

    real = httpx.AsyncClient
    monkeypatch.setattr(licence.httpx, "AsyncClient", lambda **how: real(transport=httpx.MockTransport(lambda _: httpx.Response(404, text=answer)), **how))
    with pytest.raises(OutOfReach):
        run(licence.ask_service("check", {}))


# ------------------------------------------------------------------ telling people
def test_people_hear_a_week_before_the_trial_ends_and_once_when_it_has(tmp_path):
    licence, stops = a_licence(tmp_path, trial_from=NOW), ["Alerts by email stop"]
    assert licence.news(stops, NOW + 10 * DAY) is None
    title, words = licence.news(stops, NOW + 23 * DAY)
    assert title == "Your free trial ends in 7 days" and "Alerts by email stop" in words
    assert licence.news(stops, NOW + 24 * DAY) is None, "once is enough"
    title, words = licence.news(stops, NOW + 31 * DAY)
    assert title == "Your free trial has ended" and "Nothing has been deleted" in words
    assert licence.news(stops, NOW + 32 * DAY) is None


def test_nobody_is_told_when_it_makes_no_difference(tmp_path):
    licence = a_licence(tmp_path, trial_from=NOW)
    assert licence.news([], NOW + 25 * DAY) is None and licence.news([], NOW + 31 * DAY) is None


def test_people_hear_before_a_licence_that_cannot_be_checked_stops(tmp_path):
    service = Service()
    licence = a_licence(tmp_path, service, trial_from=NOW - 60 * DAY)
    run(licence.use(KEY, NOW))
    service.says = OutOfReach("ConnectError")
    run(licence.look(NOW + 2 * DAY))
    assert licence.news(["x"], NOW + 2 * DAY) is None
    assert "can't be checked" in licence.news(["x"], NOW + 20 * DAY)[0]
    assert "couldn't be checked" in licence.news(["x"], NOW + 26 * DAY)[0]


# ------------------------------------------------------------------ which devices are watched
def an_allowance(limit=3):
    """An empty line of devices, and a way to change how many are covered."""
    how_many = [limit]
    return Allowance(sqlite3.connect(":memory:"), lambda: how_many[0], NOW), how_many


def test_the_ones_added_first_stay_watched():
    allowance, _ = an_allowance()
    for n in range(5):
        allowance.covers(f"d{n}", "computer", NOW + n * DAY)
    allowance.still_here([f"d{n}" for n in range(5)], NOW + 5 * DAY)
    assert allowance.in_order() == ["d0", "d1", "d2", "d3", "d4"] and allowance.watched(3) == {"d0", "d1", "d2"}
    assert allowance.covers("d1", "computer", NOW + 5 * DAY) and not allowance.covers("d3", "computer", NOW + 5 * DAY)


def test_a_whole_network_found_at_once_starts_with_what_an_office_cannot_do_without():
    allowance, _ = an_allowance()
    for n, kind in enumerate(("light", "mobile", "computer", "switch", "server", "storage")):
        allowance.covers(kind, kind, NOW + n)
    assert allowance.in_order() == ["server", "storage", "switch", "computer", "light", "mobile"]


def test_someone_can_choose_and_what_they_untick_goes_last():
    allowance, _ = an_allowance()
    for n in range(6):
        allowance.covers(f"d{n}", "computer", NOW + n * DAY)
    allowance.still_here([f"d{n}" for n in range(6)], NOW + 6 * DAY)
    allowance.choose(["d5"], 3)
    assert allowance.watched(3) == {"d5", "d3", "d4"}, "the ones just left out aren't put straight back"
    with pytest.raises(ValueError, match="Untick 1"):
        allowance.choose(["d0", "d1", "d2", "d3"], 3)
    allowance.choose(["d0", "nobody", "d0", "d1", "d2"], 3)
    assert allowance.watched(3) == {"d0", "d1", "d2"}


def test_a_place_goes_to_the_next_when_a_device_is_removed_or_missing():
    allowance, how_many = an_allowance()
    for n in range(5):
        allowance.covers(f"d{n}", "computer", NOW + n)
    allowance.forget("d0")
    assert allowance.watched(3) == {"d1", "d2", "d3"}
    allowance.still_here(["d2", "d3", "d4"], NOW + 600)
    assert "d1" in allowance.watched(3), "not straight away: it may only not have answered yet"
    allowance.still_here(["d2", "d3", "d4"], NOW + 1200)
    assert allowance.watched(3) == {"d2", "d3", "d4"}
    allowance.still_here(["d1", "d2", "d3", "d4"], NOW + 5 * DAY)
    assert allowance.watched(3) == {"d1", "d2", "d3"}, "it has its place back"
    again = Allowance(allowance.db, allowance.limit, NOW + 6 * DAY)
    assert again.watched(3) == {"d1", "d2", "d3"}, "and a restart changes nothing"
    again.still_here(["d2", "d3", "d4"], NOW + 40 * DAY)
    assert "d1" not in again.in_order(), "after a month it's forgotten"
    how_many[0] = None
    assert allowance.covers("d9", "computer", NOW), "with no limit everything is"


def test_a_device_that_rests_is_only_a_name(tmp_path):
    store, covered = Store(tmp_path), {"on": False}
    seen = []
    store.on_reading = seen.append
    broken = lambda: Device("d", "PC", "computer", "s", checks=[Check("Disk C:", Status.CRIT, "Full")], gauges=[Gauge("Disk C:", 99.0)], info={"IP": "10.0.0.9"})  # noqa: E731
    store.upsert(broken())
    assert store.problem_times("d")[0] and len(store.events()) == 1
    store.covers = lambda device: covered["on"]
    store.look_again()
    here = store.devices["d"]
    assert here.resting and not here.checks and not here.gauges and here.info == {"IP": "10.0.0.9"} and stage(here, None, NOW, {}) == "resting"
    store.upsert(broken())
    store.source_failed("s", "Something", "computer", "No answer")
    assert store.devices["d"].resting and store.problem_times("d") == (None, None) and len(seen) == 1
    assert not [e for e in store.events() if e["device_id"] == "d" and e["new_status"] != "crit"], "going to rest isn't news"
    covered["on"] = True
    store.look_again()
    assert not store.devices["d"].resting and store.devices["d"].status == Status.UNKNOWN
    well = Device("d", "PC", "computer", "s", checks=[Check("Disk C:", Status.OK, "Fine")])
    before = len(store.events())
    store.upsert(well)
    assert len(store.events()) == before, "nor is waking up well"


# ------------------------------------------------------------------ the free edition, in the whole program
@pytest.fixture
def free(client, monkeypatch):
    """Box Beacon in the free edition, as it is once the trial is over. Everything is put back afterwards."""
    kept, tidy = main.licence.kept, dict(main.licence.kept)
    kept.update(id="ABC123", trial_from=time.time() - 40 * DAY, key="", seat="", ended="", told="stopped")
    main.allowance.seen = {device: 0.0 for device in main.allowance.seen}  # what other tests made up isn't there any more
    main.licence_changed()
    yield client
    kept.update(tidy)
    main.licence_changed()


def with_devices(client, auth, many):
    """Some computers that have reported. Give back their ids."""
    names = [f"rack{n:02}" for n in range(many)]
    for name in names:
        client.post("/api/agent/report", headers={"Authorization": "Bearer test-agent-token"}, json={"id": name, "name": name, "type": "linux", "ip": "", "metrics": {"cpu": 99.9}, "disks": []})
    return [f"agent:{name}" for name in names]


def test_ten_devices_are_watched_and_the_rest_are_grey(free, auth):
    ids = with_devices(free, auth, 13)
    main.look_at_licence()  # as it does every half minute: a server that has just reported can take the place of something less important
    try:
        now = free.get("/api/state", headers=auth).json()
        resting = [d for d in now["devices"] if d["stage"] == "resting"]
        assert now["licence"]["count"] - len(resting) == 10 == now["licence"]["devices"] and now["stages"]["resting"] == len(resting) == now["counts"]["resting"]
        assert all(d["checks"] == [] == d["gauges"] and "covers 10 devices" in d["summary"] for d in resting)
        # The wall screen shows the same, and never says why.
        wall = main.wall_view(main.state_payload(), [])
        assert sum(d["stage"] == "resting" for d in wall["devices"]) == len(resting) and "licence" not in wall
        page = free.get("/api/licence", headers=auth).json()
        assert page["limit"] == 10 and sum(r["watched"] for r in page["rows"]) == 10
        swapped = [r["id"] for r in page["rows"] if r["watched"]][1:] + [resting[0]["id"]]
        page = free.put("/api/licence/devices", headers=auth, json={"watch": swapped}).json()
        assert {r["id"] for r in page["rows"] if r["watched"]} == set(swapped)
        assert next(d for d in free.get("/api/state", headers=auth).json()["devices"] if d["id"] == resting[0]["id"])["stage"] != "resting", "an agent's last report is used at once"
        assert free.put("/api/licence/devices", headers=auth, json={"watch": [r["id"] for r in page["rows"]]}).status_code == 400
        assert free.put("/api/licence/devices", headers=auth, json={"watch": "all"}).status_code == 400
        # Nothing is said about how a resting device is: not in the issues, the updates or a spreadsheet.
        asleep = {d["id"] for d in free.get("/api/state", headers=auth).json()["devices"] if d["stage"] == "resting"}
        problems, _, known = main.problems_now(time.time())
        assert not asleep & (known | {p.device_id for p in problems})
        assert not asleep & {row["device"] for row in free.get("/api/patches", headers=auth).json()["rows"]}
        assert "Not watched" in free.get("/api/export/devices", headers=auth).text
    finally:
        for one in ids:
            free.delete(f"/api/devices/{one}", headers=auth)
    assert not [r for r in free.get("/api/licence", headers=auth).json()["rows"] if r["id"] in ids]


def test_every_route_that_needs_a_licence_is_refused_and_everything_else_works(free, auth):
    from tests.test_users import every_route

    real = [(method, path) for method, path in every_route()]
    for start, methods, feature in ROUTES:
        assert feature in FEATURES and any(path.startswith(start) and method in methods for method, path in real), f"{start} isn't there any more"
    for method, path in real:
        if method != "GET" or "{" in path or not path.startswith("/api/") or path.startswith(("/api/enrol", "/api/updater")):
            continue
        answer = free.get(path, headers=auth)
        if needed_for(method, path):
            assert answer.status_code == 402 and answer.json()["needs"] == needed_for(method, path), path
        else:
            assert answer.status_code != 402, path


def test_during_the_trial_nothing_is_refused(client, auth):
    for path in ("/api/reports/week", "/api/cloud/storage", "/api/settings/changes", "/api/v1/summary"):
        assert client.get(path, headers=auth).status_code == 200, path


def test_the_free_edition_looks_back_a_week(free, auth):
    for span, code in (("day", 200), ("week", 200), ("month", 402), ("year", 402)):
        assert free.get(f"/api/history/agent:x?label=CPU&span={span}", headers=auth).status_code == code, span
        assert free.get(f"/api/export/readings?device=x&label=CPU&span={span}", headers=auth).status_code == code, span
    assert len(free.get("/api/internet?days=365", headers=auth).json()["days"]) == 7 and main.lists.furthest_back() == 7 * DAY


def test_the_free_edition_tells_one_phone(free, auth):
    add = lambda **what: free.post("/api/settings/alerts/channels", headers=auth, json={"gets": "all", **what})  # noqa: E731
    channels = main.settings.values["alerts"]["channels"]
    try:
        assert add(kind="slack", name="IT", url="https://hooks.slack.com/services/x").status_code == 402
        assert add(kind="phone", name="Sam").status_code == 200
        assert add(kind="phone", name="Alex").status_code == 402
        # Ones that were set up during the trial stay in the list, but aren't used.
        channels.append({**channels[0], "id": "a-2", "name": "Alex"})
        channels.append({"id": "a-3", "kind": "slack", "name": "IT", "gets": "all", "on": True, "url": "https://hooks.slack.com/services/x"})
        waiting = lambda: {c["name"]: c["status"]["waiting"] for c in main.channels.view()}  # noqa: E731
        main.tell_news("Something new", [main.Story("Something new", "It joined.", "news", "")], time.time())
        assert waiting() == {"Sam": 1, "Alex": 0, "IT": 0}
        assert [c["needs_licence"] for c in main.channels.view()] == [False, True, True]
        assert free.post("/api/settings/alerts/channels/a-3/test", headers=auth).status_code == 402
        # The last message before they stop goes to them all.
        main.tell_news("Your free trial has ended", [main.Story("Your free trial has ended", "...", "news", "")], time.time(), everyone=True)
        assert waiting() == {"Sam": 2, "Alex": 1, "IT": 1}
        assert "2 phones, channels or webhooks stop getting alerts" in main.what_stops()
    finally:
        for channel in list(channels):
            free.delete(f"/api/settings/alerts/channels/{channel['id']}", headers=auth)


def test_email_and_the_weekly_report_wait_for_a_licence(free, auth):
    email, before = main.settings.values["email"], dict(main.settings.values["email"])
    email.update({"enabled": True, "from": "a@example.com", "recipients": [{"email": "sam@example.com", "gets": "all", "weekly": True}]})
    waiting = lambda: main.outbox.status()["waiting"]  # noqa: E731
    try:
        start = waiting()
        main.tell_news("New", [main.Story("New", "x", "news", "")], time.time())
        main.settings.values["reports"]["weekly_sent"] = ""
        main.send_weekly_report()
        assert waiting() == start and main.settings.values["reports"]["weekly_sent"] == ""
        assert free.put("/api/settings/email", headers=auth, json={}).status_code == 402
        assert free.get("/api/settings/email", headers=auth).status_code == 200
    finally:
        email.clear()
        email.update(before)
        main.outbox.forget()


def test_downtime_is_kept_but_does_not_count_and_can_be_removed(client, auth):
    window = {"id": "w1", "name": "Patching", "targets": [{"kind": "all", "id": ""}], "repeat": "once"}
    windows = main.settings.values["maintenance"]["windows"]
    windows.append(window)
    kept, tidy = main.licence.kept, dict(main.licence.kept)
    try:
        assert main.issues.windows() == [window]
        kept.update(trial_from=time.time() - 40 * DAY, key="", told="stopped")
        assert main.issues.windows() == []
    finally:
        kept.update(tidy)
        windows.remove(window)


def test_only_admins_sign_in_to_the_free_edition(free, auth):
    main.users.add("Reader Rae", "", "reader", "a-long-password-1")
    main.users.add("Admin Ada", "", "admin", "a-long-password-2")
    import base64

    login = lambda name, word: {"Authorization": "Basic " + base64.b64encode(f"{name}:{word}".encode()).decode()}  # noqa: E731
    try:
        rae, ada = login("Reader Rae", "a-long-password-1"), login("Admin Ada", "a-long-password-2")
        refused = free.get("/", headers={**rae, "Accept": "text/html"})
        assert refused.status_code == 403 and "Only admins for now" in refused.text and "/auth/signout" in refused.text
        assert "only admins can sign in" in free.get("/api/state", headers=rae).json()["detail"]
        assert free.get("/api/state", headers=ada).status_code == free.get("/api/state", headers=auth).status_code == 200
        assert free.post("/api/users", headers=auth, json={"name": "New", "role": "reader", "password": "a-long-password-3"}).status_code == 402
        rae_id = next(p["id"] for p in main.users.people.values() if p["name"] == "Reader Rae")
        assert free.delete(f"/api/users/{rae_id}", headers=auth).status_code == 200, "taking someone away never needs a licence"
    finally:
        for person in list(main.users.people):
            main.users.remove(person)


def test_a_key_for_another_program_stops_reading(free, auth):
    entry, key = main.keys.make("Dashboard", "admin")
    try:
        answer = free.get("/api/v1/summary", headers={"X-Api-Key": key})
        assert answer.status_code == 402 and answer.json()["needs"] == "keys"
    finally:
        assert free.delete(f"/api/settings/keys/{entry['id']}", headers=auth).status_code == 200


def test_adding_a_key_on_the_page_switches_everything_on(free, auth, monkeypatch):
    service = Service()
    monkeypatch.setattr(main.licence, "ask", service)
    assert free.put("/api/licence", headers=auth, json={"key": "x"}).status_code == 400
    page = free.put("/api/licence", headers=auth, json={"key": KEY}).json()
    assert page["kind"] == "paid" and page["limit"] == 30 and KEY not in json.dumps(page) and set(page["has"]) == set(FEATURES)
    assert free.get("/api/reports/week", headers=auth).status_code == 200
    assert KEY not in free.get("/api/settings/backup", headers=auth).text and KEY[-4:] in free.get("/api/settings/backup", headers=auth).text
    service.says = {"answer": "no", "why": "ended"}
    assert free.post("/api/licence/check", headers=auth).json()["kind"] == "free"
    assert free.get("/api/reports/week", headers=auth).status_code == 402
    assert free.delete("/api/licence", headers=auth).status_code == 200 and free.delete("/api/licence", headers=auth).status_code == 404


def test_only_an_admin_sees_the_licence_page():
    from app.users import may

    assert not may("power", "GET", "/api/licence") and not may("reader", "PUT", "/api/licence/devices")
