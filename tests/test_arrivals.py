"""
Tests for noticing something new on the network (app/arrivals.py), and saying whose it is.

Run with: pytest tests/test_arrivals.py
"""

import sqlite3

import pytest

from app.arrivals import LEARN_SECONDS, Arrivals, news

NOW, DAY = 4_000_000_000.0, 86400  # a long way off, so the running Box Beacon, which goes by the real clock, never gets there first


def thing(mac, name="", address="192.168.1.9", where=""):
    """Something on the network, as app/network.py describes it."""
    return {"mac": mac, "address": address, "name": name or "Unnamed device", "named": bool(name), "maker": "", "type": "other", "where": where}


def arrivals(*known):
    """A network whose first day is over, with these on it."""
    one = Arrivals(sqlite3.connect(":memory:"))
    one.look(list(known) or [thing("24:5e:be:00:00:01", "NAS")], NOW)
    return one


def test_the_first_day_is_for_learning():
    one = Arrivals(sqlite3.connect(":memory:"))
    assert one.learning_until(NOW) == 0, "nothing seen yet"
    assert one.look([thing("24:5e:be:00:00:01")], NOW) == [] and one.learning_until(NOW) == NOW + LEARN_SECONDS
    assert one.look([thing("24:5e:be:00:00:02")], NOW + DAY - 1) == [] and one.waiting(NOW + DAY) == []
    assert one.learning_until(NOW + DAY) is None


def test_something_new_is_news_once():
    one = arrivals()
    (new,) = one.look([thing("24:5e:be:00:00:01"), thing("24:5e:be:00:00:09", "Camera")], NOW + 2 * DAY)
    assert new["name"] == "Camera" and one.look([thing("24:5e:be:00:00:09", "Camera")], NOW + 2 * DAY + 30) == []
    assert [row["name"] for row in one.waiting(NOW + 2 * DAY)] == ["Camera"] and one.waiting(NOW + 20 * DAY) == [], "after two weeks it's plainly part of the place"
    # It's all still known after a restart.
    again = Arrivals(one.db)
    assert again.look([thing("24:5e:be:00:00:09")], NOW + 3 * DAY) == [] and again.since == NOW


def test_a_phone_with_a_new_made_up_address_is_the_same_phone():
    one = arrivals(thing("3a:00:00:00:00:01", "Sams-iPhone"), thing("24:5e:be:00:00:01", "Printer"))
    assert one.look([thing("7e:00:00:00:00:02", "Sams-iPhone")], NOW + 2 * DAY) == []
    assert len(one.look([thing("24:5e:be:00:00:02", "Printer")], NOW + 2 * DAY)) == 1, "a real address is a different machine, whatever it's called"
    one.look([thing("7e:00:00:00:00:03")], NOW + 2 * DAY)
    assert len(one.look([], NOW + 2 * DAY + 100)) == 1, "one without a name can't be told apart"


def test_without_a_hardware_address_the_network_address_has_to_do():
    one = arrivals(thing("", "Kettle", "192.168.1.20"))
    assert one.look([thing("", "Kettle", "192.168.1.31")], NOW + 2 * DAY) == [], "it has been given another address"
    assert one.look([thing("", "", "192.168.1.40"), thing("", "", "")], NOW + 2 * DAY) == []
    (new,) = one.look([thing("", "", "192.168.1.40")], NOW + 2 * DAY + 100)
    assert new["key"] == "at:192.168.1.40"


def test_it_waits_a_moment_for_a_name():
    """A switch sees something new before UniFi says what it's called."""
    one, key = arrivals(thing("3a:00:00:00:00:01")), "24:5e:be:00:00:09"
    assert one.look([thing(key)], NOW + 2 * DAY) == []
    (new,) = one.look([thing(key, "Till", where="port 4 of Main switch")], NOW + 2 * DAY + 30)
    assert (new["name"], new["where"], new["joined"]) == ("Till", "port 4 of Main switch", NOW + 2 * DAY)
    # A name learnt on the first day counts, even when it came later than the device.
    one.look([thing("3a:00:00:00:00:01", "Sams-iPhone")], NOW + 2 * DAY)
    assert one.look([thing("7e:00:00:00:00:02", "Sams-iPhone")], NOW + 2 * DAY + 60) == []
    # One that came and went, or was new just before a restart, is still told.
    one.look([thing("24:5e:be:00:00:0a")], NOW + 3 * DAY)
    (gone,) = Arrivals(one.db).look([], NOW + 3 * DAY + 100)
    assert gone["mac"] == "24:5e:be:00:00:0a"


def test_saying_whose_it_is():
    one = arrivals()
    one.look([thing("24:5e:be:00:00:09", "Till")], NOW + 2 * DAY)
    one.answer("24:5e:be:00:00:09", False, "Sam")
    assert one.waiting(NOW + 2 * DAY)[0]["verdict"] == "unknown"
    one.answer("24:5e:be:00:00:09", True, "Sam")
    assert one.waiting(NOW + 2 * DAY) == []
    for key in ("24:5e:be:00:00:01", "nonsense"):
        with pytest.raises(KeyError):
            one.answer(key, True, "Sam")


def test_what_it_says():
    subject, (story,) = news([thing("3a:00:00:00:00:01", "Samsung phone", where="First floor AP")], "https://bb.example", NOW)
    assert subject == "New on the network: Samsung phone" and "on First floor AP" in story.detail and "hides its real address" in story.detail and story.link == "https://bb.example/#new"
    subject, stories = news([thing(f"24:5e:be:00:00:{n:02d}", f"Plug {n}") for n in range(12)], "", NOW)
    assert subject == "12 new devices on the network" and len(stories) == 1 and "and 4 more" in stories[0].detail and stories[0].link == ""


# ------------------------------------------------------------------ through the web server
@pytest.fixture
def stranger(client, auth, office):
    """Box Beacon has learnt the office, then something plugs in to its switch."""
    from app import main
    main.arrivals.db.execute("DELETE FROM arrivals")
    main.arrivals.__init__(main.store.db)
    main.arrivals.start(NOW)
    main.settings.values["alerts"]["channels"] = [{"id": "a-9", "kind": "webhook", "name": "Test", "gets": "all", "on": True, "url": "http://127.0.0.1:9/x"}]
    key = "80:5e:c0:aa:bb:99"
    office.scan.macs["192.168.1.99"] = key
    office.scan.answered.add("192.168.1.99")
    office.network.changed()
    main.look_for_arrivals(NOW + 2 * DAY)
    main.look_for_arrivals(NOW + 2 * DAY + 100)
    yield key
    office.scan.macs.pop("192.168.1.99", None)
    office.scan.answered.discard("192.168.1.99")
    main.settings.values["alerts"]["channels"] = []
    main.channels.db.execute("DELETE FROM outbox")
    main.arrivals.db.execute("DELETE FROM arrivals")
    main.arrivals.__init__(main.store.db)
    office.network.changed()


def test_who_is_that_from_start_to_finish(client, auth, office, stranger, monkeypatch):
    from app import main
    waiting = main.channels.db.execute("SELECT subject FROM outbox WHERE way = 'a-9'").fetchall()
    assert len(waiting) == 1 and waiting[0][0].startswith("New on the network:")
    monkeypatch.setattr(main.arrivals, "waiting", lambda now=None: Arrivals.waiting(main.arrivals, NOW + 2 * DAY))
    (shown,) = client.get("/api/scan", headers=auth).json()["arrivals"]
    assert shown["id"] == stranger and shown["address"] == "192.168.1.99" and shown["maker"] and shown["unknown"] is False
    # Nobody knows it: an issue is opened, and stays open whatever the readings say.
    answer = client.post("/api/arrivals", headers=auth, json={"id": stranger, "ours": False}).json()
    issue = client.get(f"/api/issues/{answer['issue']}", headers=auth).json()
    assert issue["check_name"] == "Unknown device" and "192.168.1.99" in issue["detail"] and answer["arrivals"][0]["unknown"]
    main.look_for_issues(NOW + 2 * DAY + 5000)
    assert client.get(f"/api/issues/{answer['issue']}", headers=auth).json()["status"] == "open"
    # Then somebody does: it's off the list, and the issue is closed for good.
    assert client.post("/api/arrivals", headers=auth, json={"id": stranger, "ours": True}).json()["arrivals"] == []
    assert client.get(f"/api/issues/{answer['issue']}", headers=auth).json()["status"] == "resolved"
    assert client.post("/api/arrivals", headers=auth, json={"id": "nonsense", "ours": True}).status_code == 404


def test_ignoring_or_watching_it_answers_the_question(client, auth, office, stranger, monkeypatch):
    from app import main
    monkeypatch.setattr(main.arrivals, "waiting", lambda now=None: Arrivals.waiting(main.arrivals, NOW + 2 * DAY))
    monkeypatch.setattr(main.scan, "is_ignored", lambda mac: mac == stranger)
    assert client.get("/api/scan", headers=auth).json()["arrivals"] == [] and main.arrivals.keys[stranger] == "ours"
