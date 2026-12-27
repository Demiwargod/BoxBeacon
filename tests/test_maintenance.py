"""
Tests for app/maintenance.py - when each planned window is on.

What it needs: nothing. Dates in 2026 and 2027 are used, with their real weekdays.
"""

import time

import pytest

from app.maintenance import check_window, in_words, next_start, on_until, times

AREAS = {"network": 1}


def at(text):
    """A time such as "2026-12-23 11:00", by the local clock."""
    return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M"))


def window(**changes):
    given = {"name": "Work", "repeat": "daily", "start": "01:00", "end": "03:00", "targets": [{"kind": "all"}], **changes}
    return check_window(given, AREAS)


def show(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else None


def test_daily():
    w = window()
    assert on_until(w, at("2026-12-23 00:59")) is None
    assert show(on_until(w, at("2026-12-23 01:00"))) == "2026-12-23 03:00"
    assert on_until(w, at("2026-12-23 03:00")) is None
    assert show(next_start(w, at("2026-12-23 02:00"))) == "2026-12-24 01:00"


def test_past_midnight():
    w = window(repeat="weekly", days=[4], start="22:00", end="02:00")  # Friday night
    assert show(on_until(w, at("2026-12-25 23:00"))) == "2026-12-26 02:00"
    assert show(on_until(w, at("2026-12-26 01:59"))) == "2026-12-26 02:00"
    assert on_until(w, at("2026-12-26 23:00")) is None


def test_once():
    w = window(repeat="once", date="2099-12-27", start="21:00", end="23:30")  # one that has gone by is refused, so it's far off
    assert show(next_start(w, at("2099-12-23 11:00"))) == "2099-12-27 21:00"
    assert next_start(w, at("2099-12-28 00:00")) is None


def test_first_and_last_weekday_of_the_month():
    first = window(repeat="monthly", nth=1, weekday=0)
    assert show(next_start(first, at("2026-12-23 11:00"))) == "2027-01-04 01:00"
    last = window(repeat="monthly", nth=5, weekday=3)
    assert show(next_start(last, at("2026-12-23 11:00"))) == "2026-12-31 01:00"


def test_a_week_of_times():
    found = times(window(repeat="weekly", days=[1, 3]), at("2026-12-23 00:00"), at("2026-12-30 00:00"))
    assert [show(start) for start, _ in found] == ["2026-12-24 01:00", "2026-12-29 01:00"]


@pytest.mark.parametrize("changes, words", [
    ({}, "Every day, 01:00 to 03:00"),
    ({"repeat": "weekly", "days": [1]}, "Every Tuesday, 01:00 to 03:00"),
    ({"repeat": "weekly", "days": [0, 1, 2, 3, 4]}, "Weekdays, 01:00 to 03:00"),
    ({"repeat": "weekly", "days": [5, 6]}, "Every Saturday and Sunday, 01:00 to 03:00"),
    ({"repeat": "monthly", "nth": 1, "weekday": 0}, "First Monday of the month, 01:00 to 03:00"),
    ({"repeat": "once", "date": "2099-12-27"}, "Once, 27 Dec 2099, 01:00 to 03:00"),  # a date that is still to come, or it is refused
])
def test_in_words(changes, words):
    assert in_words(window(**changes)) == words


@pytest.mark.parametrize("changes", [
    {"name": ""}, {"start": "25:00"}, {"start": "03:00"}, {"targets": []}, {"targets": [{"kind": "area", "id": "nowhere"}]},
    {"repeat": "weekly", "days": []}, {"repeat": "weekly", "days": [9]}, {"repeat": "once", "date": "soon"},
    {"repeat": "monthly", "nth": 9, "weekday": 0}, {"repeat": "monthly"}, {"repeat": "sometimes"},
])
def test_mistakes_are_explained(changes):
    with pytest.raises(ValueError):
        window(**changes)
