"""
Tests for working out when a disk will be full (app/forecast.py).

Run with: pytest tests/test_forecast.py
"""

import random
import time

from app.forecast import Forecasts, days_until_full, in_words
from app.history import DAY, History

NOW = time.mktime((2026, 12, 20, 12, 0, 0, 0, 0, -1))


def line(start, step, days=14, wobble=0.0, seed=3):
    """A disk filling by `step` percent a day, give or take."""
    dice = random.Random(seed)
    return [(day, start + step * day + dice.uniform(-wobble, wobble)) for day in range(days)]


def test_a_steady_climb():
    assert round(days_until_full(line(60, 2))) == 7 and round(days_until_full(line(60, 2, wobble=1.5))) in range(5, 10)
    assert days_until_full(line(99, 2)) == 0.0


def test_no_alarm_without_a_reason():
    assert days_until_full(line(60, 0, wobble=2)) is None, "up and down is not up"
    assert days_until_full(line(60, -1)) is None and days_until_full(line(60, 2, days=4)) is None
    assert days_until_full([(day, 60 + (day % 7) * 3) for day in range(21)]) is None, "a weekly backup that's cleared every week"
    past_its_peak = [(day, 40 + (day % 10) * 4 + (day // 10) * 25) for day in range(18)]
    assert days_until_full(past_its_peak) is not None, "but not when it's higher than it has ever been"
    one_big_file = [(day, 60.0 if day < 12 else 80.0) for day in range(14)]
    assert days_until_full(one_big_file) is None, "one jump isn't a trend"


def history(tmp_path, *disks):
    """A history with two weeks of these disks: (device, label, start, step)."""
    kept = History(tmp_path, lambda: {"days": 30, "max_gb": 1, "daily": True, "daily_days": 365})
    for device, label, start, step in disks:
        for day in range(14):
            for hour in (0, 6, 12):
                kept.note(device, label, "%", start + step * day, NOW - (13 - day) * DAY - hour * 3600)
    kept.flush()
    return kept


def test_only_disks_that_fill_soon_are_mentioned(tmp_path):
    kept = history(tmp_path, ("nas", "Volume Data", 70, 1.5), ("nas", "Volume Slow", 20, 0.3), ("pc", "Disk C:", 50, 0), ("pc", "CPU", 10, 5))
    forecasts = Forecasts(kept)
    assert forecasts.of("nas") == {}
    forecasts.look(NOW)
    assert list(forecasts.found) == ["nas"] and list(forecasts.of("nas")) == ["Volume Data"] and forecasts.of("nas")["Volume Data"] in (6, 7)
    kept.close()


def test_in_words():
    assert in_words(12) == "Full in about 12 days at this rate" and in_words(1) == "Full in about 1 day at this rate" and in_words(0) == "Full today at this rate"


def test_a_filling_disk_gets_a_warning_and_says_so_on_its_page(client, auth, monkeypatch):
    from app import main
    from app.models import Check, Device, Gauge, Status
    monkeypatch.setitem(main.forecasts.found, "agent:filling", {"Disk /": 9, "Disk /big": 25, "Disk /red": 3})
    disks = [("Disk /", Status.OK), ("Disk /big", Status.OK), ("Disk /red", Status.CRIT)]
    for _ in range(2):  # looked at again and again, it's still only said once
        device = Device(id="agent:filling", name="Filling", category="linux", source="agent", checks=[Check(label, status, "") for label, status in disks], gauges=[Gauge(label, 80) for label, _ in disks])
        main.store.upsert(device)
        main.store.upsert(device)
    shown = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == "agent:filling")
    assert [c["detail"] for c in shown["checks"] if c["name"] == "Disk / filling up"] == ["Full in about 9 days at this rate"], "within two weeks"
    assert not [c for c in shown["checks"] if c["name"] in ("Disk /big filling up", "Disk /red filling up")], "too far off, and already red"
    assert shown["full_in"] == {"Disk /": 9, "Disk /big": 25, "Disk /red": 3}
    main.store.remove("agent:filling")
