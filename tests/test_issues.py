"""
Tests for app/issues.py - when an issue opens, closes, comes back and alerts.

These are the promises made to the people who get the emails: one alert when
something fails, one when it's back, nothing for a blip, and no way for a real
fault to stay hidden.

What it needs: nothing; time is made up, so 8 hours pass in a moment.
"""

import sqlite3

import pytest

from app.issues import Issues, Problem
from app.maintenance import check_window

AREAS = {"hardware": 1, "network": 1}
START = 1_800_000_000.0


class Office:
    """One device with one check, and a clock that can be wound on."""

    def __init__(self):
        self.now, self.windows = START, []
        self.issues = Issues(sqlite3.connect(":memory:"), lambda: self.windows)

    def wrong(self, level="crit", device="files", check="Disk /data", detail="97%"):
        return Problem(device, "File server", "hardware", check, detail, level)

    def wait(self, minutes, *problems, unsure=(), known=("files",)):
        """Look every half minute for this long. Returns the alerts that came out, as words."""
        alerts = []
        for _ in range(int(minutes * 2)):
            self.now += 30
            alerts += self.issues.sync(list(problems), set(unsure), set(known), self.now)
        return [a.kind for a in alerts]

    def story(self, number=1):
        return [line["text"] for line in self.issues.one(number, self.now)["story"]]


@pytest.fixture
def office():
    return Office()


def test_a_blip_bothers_nobody(office):
    assert office.wait(1.5, office.wrong()) == [] and office.wait(5) == []
    assert office.issues.listing(office.now) == []


def test_one_alert_when_it_fails_and_one_when_its_back(office):
    assert office.wait(60, office.wrong()) == ["new"]
    assert office.wait(60) == ["back"]
    assert office.issues.one(1)["status"] == "resolved"


def test_flapping_doesnt_close_it(office):
    office.wait(5, office.wrong())
    for _ in range(5):
        assert office.wait(1) == [] and office.wait(1, office.wrong()) == []
    assert office.issues.one(1)["status"] == "open"


def test_getting_worse_alerts_once_more(office):
    assert office.wait(5, office.wrong("warn")) == ["new"]
    assert office.wait(30, office.wrong("crit")) == ["worse"]
    assert office.wait(5, office.wrong("warn")) == []  # better again isn't news


def test_happening_again_opens_the_same_issue_with_its_story(office):
    office.wait(5, office.wrong())
    office.wait(5)
    office.now += 2 * 86400
    assert office.wait(5, office.wrong()) == ["returned"]
    issue = office.issues.one(1)
    assert issue["returned"] == 1 and issue["status"] == "open"
    assert any(line.startswith("Returned. It has happened again") for line in office.story())


def test_after_a_week_its_a_new_issue_that_points_to_the_old_one(office):
    office.wait(5, office.wrong())
    office.wait(5)
    office.now += 8 * 86400
    assert office.wait(5, office.wrong()) == ["new"]
    assert [old["id"] for old in office.issues.one(2)["earlier"]] == [1]


def test_resolved_but_still_broken_comes_back_after_an_hour(office):
    office.wait(5, office.wrong())
    office.issues.resolve(1, "Sam", office.now)
    assert office.wait(58, office.wrong()) == []
    assert office.wait(5, office.wrong()) == ["returned"]
    assert "Still wrong an hour after it was resolved" in office.story()[-1]


def test_resolved_and_really_fixed_stays_resolved(office):
    office.wait(5, office.wrong())
    office.issues.resolve(1, "Sam", office.now)
    assert office.wait(180) == []
    assert office.issues.one(1)["closed_by"] == "Sam"


def test_resolved_fixed_then_broken_again_alerts_without_waiting_the_hour(office):
    office.wait(5, office.wrong())
    office.issues.resolve(1, "Sam", office.now)
    office.wait(5)
    assert office.wait(5, office.wrong()) == ["returned"]


def test_a_mute_holds_the_alert_then_gives_it_back(office):
    office.wait(5, office.wrong())
    office.issues.mute("issue", "1", "File server", 8, "Sam", "On it", office.now)
    assert office.wait(8 * 60 - 1, office.wrong()) == []
    assert office.wait(3, office.wrong()) == ["unmuted"]
    assert office.issues.counts(office.now) == {"open": 1, "muted": 0}


def test_muted_and_fixed_still_says_its_back(office):
    office.wait(5, office.wrong())
    office.issues.mute("device", "files", "File server", 4, "Sam", "", office.now)
    assert office.wait(5) == ["back"]


def test_something_new_on_a_muted_device_waits_for_the_mute(office):
    office.issues.mute("area", "hardware", "All of Hardware", 1, "Sam", "", office.now)
    assert office.wait(58, office.wrong()) == []
    assert office.issues.counts(office.now) == {"open": 0, "muted": 1}
    assert office.wait(5, office.wrong()) == ["unmuted"]


def test_nothing_is_said_about_something_that_broke_and_was_fixed_while_muted(office):
    office.issues.mute("all", "", "Everything", 2, "Sam", "", office.now)
    assert office.wait(10, office.wrong()) + office.wait(10) == []


@pytest.mark.parametrize("hours", [0, -1, 8.01, 24, "lots", None, float("nan"), float("inf")])
def test_a_mute_is_never_longer_than_8_hours(office, hours):
    with pytest.raises(ValueError):
        office.issues.mute("all", "", "Everything", hours, "Sam", "", office.now)


def test_ending_a_mute_by_hand_sends_nothing(office):
    office.wait(5, office.wrong())
    office.issues.mute("issue", "1", "x", 2, "Sam", "", office.now)
    office.issues.unmute(office.issues.mutes(office.now)[0]["id"], "Sam", office.now)
    assert office.wait(10, office.wrong()) == []


def test_alerts_wait_for_a_maintenance_window_to_end(office):
    import time
    clock = lambda minutes: time.strftime("%H:%M", time.localtime(office.now + minutes * 60))
    office.windows.append(check_window({"name": "Updates", "repeat": "daily", "start": clock(-5), "end": clock(30),
                                        "targets": [{"kind": "device", "id": "files"}]}, AREAS))
    assert office.wait(25, office.wrong()) == []
    assert office.issues.listing(office.now)[0]["quiet"]["how"] == "maintenance"
    assert office.wait(10, office.wrong()) == ["new"]


def test_planned_work_on_a_switch_covers_what_is_behind_it(office):
    """The file server is on the switch being updated. Losing it is expected; its disk filling up is still news."""
    from datetime import datetime
    office.issues.behind = {"files": "switch", "switch": "gateway", "gateway": ""}.get
    clock = lambda minutes: datetime.fromtimestamp(office.now + minutes * 60).strftime("%H:%M")  # noqa: E731
    office.windows.append(check_window({"name": "Switch firmware", "repeat": "daily", "start": clock(-5), "end": clock(30), "targets": [{"kind": "device", "id": "switch"}]}, AREAS))
    assert office.wait(20, office.wrong("down", check="Agent", detail="No report from its agent")) == []
    assert office.wait(5, office.wrong("down", check="Agent"), office.wrong()) == ["new"]
    assert office.wait(20, office.wrong("down", check="Agent"), office.wrong()) == ["new"]  # the work is over, and it still isn't back
    office.issues.behind = {"files": "switch", "switch": "files"}.get
    assert office.issues.on_the_way_out("files") == ["switch", "files"]  # said wrongly, in a circle: it still ends


def test_losing_touch_never_looks_like_a_repair(office):
    office.wait(5, office.wrong())
    assert office.wait(600, unsure=["files"]) == []
    assert office.wait(600, unsure=[("files", "Disk /data")]) == []
    assert office.issues.one(1)["status"] == "open"


def test_a_restart_doesnt_close_or_repeat_anything(office):
    office.wait(5, office.wrong())
    office.issues = Issues(office.issues.db, lambda: [])
    assert office.wait(3, known=[]) == []  # the device isn't in the list yet
    assert office.wait(10, office.wrong()) == []
    assert office.issues.one(1)["status"] == "open"


def test_a_removed_device_closes_quietly(office):
    office.wait(5, office.wrong())
    assert office.wait(15, known=[]) == []
    assert office.issues.one(1)["status"] == "resolved"


def test_comments_and_owner_are_in_the_story(office):
    office.wait(5, office.wrong())
    office.issues.comment(1, "Sam", "Cleared the old copies", office.now)
    office.issues.give_to(1, "Sam", "Sam", office.now)
    office.issues.give_to(1, "Jo", "Sam", office.now)
    assert office.story()[-3:] == ["Cleared the old copies", "Sam took this issue", "Sam gave this issue to Jo"]
    assert office.issues.listing(office.now)[0]["comments"] == 1
    for bad in ("", "   ", "x" * 5000):
        with pytest.raises(ValueError):
            office.issues.comment(1, "Sam", bad, office.now)


def test_opening_again_by_hand_doesnt_email_anyone(office):
    office.wait(5, office.wrong())
    office.wait(5)
    office.issues.reopen(1, "Sam", office.now)
    assert office.wait(1, office.wrong()) == []
    with pytest.raises(ValueError):
        office.issues.reopen(1, "Sam", office.now)


def test_old_resolved_issues_are_deleted_with_their_comments(office):
    office.wait(5, office.wrong())
    office.wait(5)
    office.issues.prune(365, office.now + 364 * 86400)
    assert office.issues.one(1)
    office.issues.prune(365, office.now + 366 * 86400)
    with pytest.raises(KeyError):
        office.issues.one(1)
    assert office.issues.db.execute("SELECT COUNT(*) FROM issue_story").fetchone()[0] == 0
