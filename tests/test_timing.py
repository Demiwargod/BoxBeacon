"""
Tests for problem timing (app/timing.py) and the store's memory of when
problems started and how each area looked over the last 24 hours.
"""

from app.models import Check, Device, Status
from app.store import Store
from app.timing import STAGE_RANK, is_down, scale, stage

TIMING = {"amber_hours": 1, "purple_hours": 8}
HOUR = 3600


def device(*checks):
    return Device(id="d", name="NAS2", category="qnap", source="qnap", checks=list(checks))


def test_critical_turns_amber_red_then_purple():
    disk = device(Check("Disk 3", Status.CRIT, "failing"))
    now = 100 * HOUR
    assert stage(disk, now - 0.5 * HOUR, now, TIMING) == "warn"
    assert stage(disk, now - 2 * HOUR, now, TIMING) == "crit"
    assert stage(disk, now - 9 * HOUR, now, TIMING) == "purple"


def test_red_grows_from_twice_to_three_times():
    now = 100 * HOUR
    assert scale("crit", now - 1 * HOUR, now, TIMING) == 2.0
    assert scale("crit", now - 4.5 * HOUR, now, TIMING) == 2.5
    assert scale("crit", now - 20 * HOUR, now, TIMING) == 3.0
    assert scale("purple", now - 20 * HOUR, now, TIMING) == 3.0
    assert scale("warn", None, now, TIMING) == 1.25
    assert scale("ok", None, now, TIMING) == 1.0


def test_down_skips_the_timing_and_is_twice_the_size():
    offline = device(Check("Connection", Status.CRIT, "Offline"))
    assert is_down(offline)
    assert stage(offline, None, 0, TIMING) == "down"
    assert scale("down", None, 0, TIMING) == 2.0
    assert not is_down(device(Check("Connection", Status.WARN, "Slow")))


def test_warnings_stay_amber():
    assert stage(device(Check("Firmware", Status.WARN)), None, 10 * HOUR, TIMING) == "warn"


def test_store_remembers_when_problems_started(tmp_path):
    store = Store(str(tmp_path))
    store._track_problem("d", Status.WARN, now=1000)
    store._track_problem("d", Status.CRIT, now=2000)
    store._track_problem("d", Status.CRIT, now=3000)
    assert store.problem_times("d") == (1000, 2000)
    assert Store(str(tmp_path)).problem_times("d") == (1000, 2000)  # kept over a restart
    store._track_problem("d", Status.OK, now=4000)
    assert store.problem_times("d") == (None, None)


def test_area_history_keeps_the_worst_of_each_half_hour(tmp_path):
    store = Store(str(tmp_path))
    start = 1000 * 1800
    store.record_areas({"network": STAGE_RANK["ok"]}, now=start)
    store.record_areas({"network": STAGE_RANK["crit"]}, now=start + 60)
    store.record_areas({"network": STAGE_RANK["ok"]}, now=start + 120)
    store.record_areas({"network": STAGE_RANK["warn"]}, now=start + 1800)
    slots = store.area_history(["network"], now=start + 1800, slots=3)["network"]
    assert slots == [None, STAGE_RANK["crit"], STAGE_RANK["warn"]]
