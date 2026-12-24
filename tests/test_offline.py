"""
Tests for "Offline": a PC, laptop, phone or tablet that stops answering goes
grey and isn't a problem, while a server, Pi or anything else flashes red.
"""

import time

from app.agents import build_device
from app.device_types import TYPES, comes_and_goes
from app.models import Check, Device, Status
from app.store import Store
from app.timing import STAGE_RANK, scale, stage

TIMING = {"amber_hours": 1, "purple_hours": 8}


def device(status=Status.CRIT, seen=None, ident="agent:lap", extra=()):
    return Device(id=ident, name="Sales laptop", category="windows", source="agent", last_seen=seen or time.time(),
                  checks=[Check("Agent", status, "No report for 2h" if status else ""), *extra])


def test_only_things_people_switch_off_come_and_go():
    """A smart plug that's switched off is no fault. An alarm, a camera or a printer that stops answering is."""
    assert {key for key in TYPES if comes_and_goes(key)} == {"computer", "mobile", "tablet", "printer3d", "plug", "smartswitch", "light", "doorbell", "speaker", "tv", "appliance", "smart"}


def test_offline_is_grey_normal_size_and_below_ok():
    assert stage(device(), None, 0, TIMING, may_be_off=True) == "offline"
    assert stage(device(), None, 0, TIMING) == "down"
    assert stage(device(Status.OK), None, 0, TIMING, may_be_off=True) == "ok"
    assert scale("offline", None, 0, TIMING) == 1.0
    assert STAGE_RANK["offline"] < STAGE_RANK["ok"]
    # These numbers are in people's databases (the 24-hour bars), so they must stay as they are.
    assert [STAGE_RANK[s] for s in ("ok", "unknown", "warn", "crit", "purple", "down")] == [0, 1, 2, 3, 4, 5]


def test_store_remembers_when_it_went_off_and_leaves_its_problems_alone(tmp_path):
    store = Store(str(tmp_path))
    store.may_be_off = lambda d: True
    disk = Check("Disk C:", Status.CRIT, "95%")
    store.upsert(device(Status.OK, extra=[disk]))
    before = store.problem_times("agent:lap")
    left = time.time() - 7200
    store.upsert(device(seen=left, extra=[disk]))
    assert store.offline_since("agent:lap") == left           # when it was last heard from
    assert store.problem_times("agent:lap") == before         # the full disk is still a problem when it's back
    assert store.events()[0]["new_status"] == "offline"
    store.upsert(device(seen=left, extra=[disk]))
    assert len(store.events()) == 2                           # said once, not every time it's checked

    again = Store(str(tmp_path))                              # kept over a restart
    assert again.offline_since("agent:lap") == left
    again.may_be_off = lambda d: True
    again.upsert(device(Status.OK))
    assert again.offline_since("agent:lap") is None
    assert again.problem_times("agent:lap") == (None, None)


def test_being_off_overnight_doesnt_age_a_new_problem(tmp_path):
    store = Store(str(tmp_path))
    store.may_be_off = lambda d: True
    store.upsert(device(seen=time.time() - 12 * 3600))
    store.upsert(device(Status.OK, extra=[Check("Disk C:", Status.CRIT, "95%")]))
    _, crit_since = store.problem_times("agent:lap")
    assert time.time() - crit_since < 5                       # starts now, not 12 hours ago


def test_a_nas_going_down_is_listed_under_recent_changes(tmp_path):
    store = Store(str(tmp_path))
    nas = Device(id="qnap:NAS1", name="NAS1", category="qnap", source="qnap:NAS1", checks=[Check("CPU", Status.OK)])
    store.replace_source("qnap:NAS1", [nas])
    store.source_failed("qnap:NAS1", "NAS1", "qnap", "No answer")
    assert [(e["old_status"], e["new_status"]) for e in store.events()] == [("ok", "crit")]


def test_dashboard_and_wall_show_offline_until_its_type_says_always_on(client, auth, monkeypatch):
    from app.main import cfg, classified, record_areas, state_payload, store
    from app.wall import wall_view

    payload = {"id": "lap-test", "name": "Sales laptop", "type": "windows", "os": "Windows 11 Pro",
               "metrics": {"cpu_percent": 5, "mem_percent": 20}}
    left = time.time() - 3 * 3600
    ident = "agent:lap-test"
    store.upsert(build_device("lap-test", payload, left, cfg))
    try:
        state = client.get("/api/state", headers=auth).json()
        laptop = next(d for d in state["devices"] if d["id"] == ident)
        assert (laptop["stage"], laptop["status"], laptop["down"], laptop["scale"]) == ("offline", "offline", False, 1.0)
        assert laptop["since"] == left
        assert next(c for c in laptop["checks"] if c["name"] == "Agent")["status"] == "offline"
        assert laptop["summary"].startswith("No report for 3h")
        assert state["stages"]["offline"] >= 1 and state["counts"]["offline"] == state["stages"]["offline"]
        assert "offline" in [d["stage"] for d in wall_view(state_payload())["devices"]]
        # It never counts against the 24-hour bars.
        noted = {}
        monkeypatch.setattr(store, "record_areas", lambda worst, now=None: noted.update(worst))
        record_areas()
        others = [STAGE_RANK[r[3]] for r in classified() if r[2] == "hardware" and r[0].id != ident]
        assert noted["hardware"] == max([0, *others])

        client.put(f"/api/device-types/devices/{ident}", headers=auth, json={"type": "server"})
        store.upsert(build_device("lap-test", payload, left, cfg))
        state = client.get("/api/state", headers=auth).json()
        laptop = next(d for d in state["devices"] if d["id"] == ident)
        assert (laptop["stage"], laptop["down"], laptop["scale"]) == ("down", True, 2.0)
        assert store.offline_since(ident) is None
    finally:
        client.put(f"/api/device-types/devices/{ident}", headers=auth, json={"type": "auto"})
        client.delete(f"/api/devices/{ident}", headers=auth)
        store.remove(ident)
