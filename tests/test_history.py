"""
Tests for app/history.py - the readings behind the graphs.

Covers what the owner of a year of history relies on: every reading for the
days chosen, then exactly one average a day, never more space than allowed,
and a dead machine never looking alive.

What it needs: nothing; each test has its own throw-away folder.
"""

import time

import pytest

from app.history import DAY, GB, History, day_number, day_start
from app.models import Device, Gauge

NOW = time.mktime((2026, 12, 23, 12, 0, 0, 0, 0, -1))


def pi(value, when, label="CPU"):
    """A device whose one reading was `value` at `when`."""
    return Device(id="agent:pi", name="Pi", category="pi", source="agent", gauges=[Gauge(label, value)], last_seen=when)


@pytest.fixture
def limits():
    return {"days": 30, "max_gb": 30, "daily": True, "daily_days": 365}


@pytest.fixture
def history(tmp_path, limits):
    kept = History(tmp_path, lambda: limits)
    yield kept
    kept.close()


def fill(history, days, each_day=4):
    """`days` days of readings up to NOW. Each day's readings are its number, plus and minus 1."""
    for ago in range(days, -1, -1):
        for part in range(each_day):
            when = NOW - ago * DAY - part * 600
            history.record(pi(ago + (1 if part % 2 else -1), when), now=when)
    history.flush()


def count(history, table):
    return history.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_readings_are_written_together_not_one_by_one(history):
    history.record(pi(10, NOW), now=NOW)
    history.record(pi(20, NOW + 60), now=NOW + 60)
    assert count(history, "readings") == 0
    assert history.flush() == 2 and count(history, "readings") == 2


def test_a_machine_that_stopped_reporting_leaves_a_gap(history):
    # The watchdog hands over the same device again and again, with the same last reading.
    for later in range(0, 3600, 30):
        history.record(pi(50, NOW), now=NOW + later)
    assert history.flush() == 1


def test_an_old_reading_after_a_restart_never_changes_an_average(history):
    history.record(pi(99, NOW - 40 * DAY), now=NOW)
    assert history.flush() == 0


def test_old_days_become_one_average_each(history):
    fill(history, 40)
    history.tidy(NOW)
    days = dict(history.db.execute("SELECT day, average FROM daily"))
    assert len(days) == 10  # 31 to 40 days ago
    assert days[day_number(NOW - 35 * DAY)] == 35.0
    oldest = history.db.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
    assert oldest >= day_start(day_number(NOW - 30 * DAY))


def test_tidying_again_changes_nothing(history):
    fill(history, 40)
    history.tidy(NOW)
    before = list(history.db.execute("SELECT * FROM daily"))
    history.tidy(NOW)
    assert list(history.db.execute("SELECT * FROM daily")) == before


def test_averages_are_dropped_when_switched_off_or_too_old(history, limits):
    fill(history, 40)
    history.tidy(NOW)
    limits["daily_days"] = 35
    history.tidy(NOW)
    assert count(history, "daily") == 5
    limits["daily"] = False
    history.tidy(NOW)
    assert count(history, "daily") == 0


def test_never_uses_more_space_than_allowed(history, limits):
    fill(history, 25, each_day=140)
    full = history.size()
    limits["max_gb"] = full * 0.6 / GB
    history.tidy(NOW)
    assert history.size() <= full * 0.6
    # The oldest days went first, and each left its average behind. Today is untouched.
    assert count(history, "daily") >= 1
    assert history.db.execute("SELECT COUNT(*) FROM readings WHERE ts > ?", (day_start(day_number(NOW)),)).fetchone()[0] > 0


def test_a_tiny_limit_still_keeps_today(history, limits):
    fill(history, 3)
    limits["max_gb"] = 0.0000001
    history.tidy(NOW)
    assert count(history, "readings") > 0


def test_graph_joins_averages_and_readings_in_order(history):
    fill(history, 60)
    history.tidy(NOW)
    year = history.graph("agent:pi", "CPU", "year", NOW)
    assert len(year) == 61 and [t for t, _ in year] == sorted(t for t, _ in year)
    assert year[0][1] == 60.0 and year[30][1] == 30.0  # an average from the table, and one worked out now


def test_graph_never_sends_more_points_than_fit(history):
    for minute in range(3 * 1440):
        history.record(pi(minute % 100, NOW - minute * 60), now=NOW - minute * 60)
    assert 250 <= len(history.graph("agent:pi", "CPU", "day", NOW)) <= 301
    assert len(history.graph("agent:pi", "CPU", "week", NOW)) <= 301


def test_a_month_is_filled_in_from_averages_when_fewer_days_are_kept(history, limits):
    limits["days"] = 7
    fill(history, 29)
    history.tidy(NOW)
    month = history.graph("agent:pi", "CPU", "month", NOW)
    assert round(month[0][1]) == 29 and month[-1][1] in (-1.0, 0.0, 1.0)
    assert [t for t, _ in month] == sorted(t for t, _ in month)


def test_unknown_things_give_an_empty_graph(history):
    assert history.graph("nobody", "CPU", "day") == []
    fill(history, 1)
    assert history.graph("agent:pi", "CPU", "century") == []


def test_forgetting_a_device_removes_all_of_it(history):
    fill(history, 40)
    history.tidy(NOW)
    history.record(pi(5, NOW + 60), now=NOW + 60)
    history.forget("agent:pi")
    assert history.flush() == 0
    assert [count(history, t) for t in ("series", "readings", "daily")] == [0, 0, 0]


def test_everything_is_still_there_after_a_restart(tmp_path, limits):
    first = History(tmp_path, lambda: limits)
    first.record(pi(42, NOW), now=NOW)
    first.close()
    again = History(tmp_path, lambda: limits)
    assert again.labels("agent:pi") == [{"label": "CPU", "unit": "%", "max": 100.0}]
    assert again.graph("agent:pi", "CPU", "day", NOW + 60)[0][1] == 42
    again.close()
