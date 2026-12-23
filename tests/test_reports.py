"""
Tests for agents that only say what's new: app/reports.py, and the server's side of the conversation.

What it checks: changes are fitted into the last full report, whatever isn't
mentioned stays as it was, and anything that doesn't fit is answered with "send
a full report" rather than guessed at.
What it needs: `client` and `auth` from conftest.py.
"""

import time

import pytest

from app import reports
from app.config import DEFAULTS
from tests.conftest import TOKEN_HEADER

FULL = {"id": "quiet-pi", "name": "Quiet Pi", "type": "pi", "hostname": "quiet-pi", "os": "Debian", "uptime_s": 1000,
        "metrics": {"cpu_percent": 5, "mem_percent": 40}, "disks": [{"mount": "/", "percent": 30}], "issues": []}


def test_changes_are_fitted_in_and_the_rest_stays():
    kept = (reports.with_receipt(FULL), 100.0)
    receipt = kept[0]["_receipt"]
    now = reports.fit_in(kept, {"since": receipt, "changes": {"metrics": {"cpu_percent": 71, "mem_percent": 40}}}, 160.0)
    assert now["metrics"]["cpu_percent"] == 71 and now["disks"] == FULL["disks"]
    assert now["uptime_s"] == 1060  # nobody has to send this: it goes on by itself
    # after a restart it doesn't, and the agent says so
    assert reports.fit_in(kept, {"since": receipt, "changes": {"uptime_s": 12}}, 160.0)["uptime_s"] == 12


@pytest.mark.parametrize("message", [{"since": "wrong"}, {"since": ""}, {"since": None}, {"since": ["x"]}])
def test_changes_to_a_report_it_does_not_have_are_refused(message):
    assert reports.fit_in((reports.with_receipt(FULL), 100.0), message, 160.0) is None
    assert reports.fit_in((dict(FULL), 100.0), message, 160.0) is None  # a report from an agent that never got a receipt
    assert reports.fit_in(None, message, 160.0) is None


def test_odd_changes_are_left_out():
    kept = (reports.with_receipt(FULL), 100.0)
    now = reports.fit_in(kept, {"since": kept[0]["_receipt"], "changes": ["not", "an", "object"]}, 160.0)
    assert now["metrics"] == FULL["metrics"]


def test_how_long_an_agent_may_be_quiet_follows_the_config():
    told = lambda minutes: reports.may_be_quiet_for({"agents": {"stale_minutes": minutes}})  # noqa: E731
    assert (told(5), told(15), told(1)) == (120, 360, 60)
    assert told(600) * 1.5 < 86400 / 300 * 3.5  # a graph of one day leaves a gap where nothing was heard for longer than this
    # three goes at being heard before it would count as gone
    assert DEFAULTS["agents"]["stale_minutes"] * 60 > told(DEFAULTS["agents"]["stale_minutes"]) + 2 * 60


def test_a_whole_conversation(client, auth):
    """A full report, a sign of life, a change, and what happens when the receipt is wrong."""
    say = lambda message: client.post("/api/agent/report", headers=TOKEN_HEADER, json=message)  # noqa: E731
    page = lambda: next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == "agent:quiet-pi")  # noqa: E731
    first = say(FULL).json()
    assert first["quiet_s"] == 120 and first["receipt"] and page()["status"] == "ok"
    alive = say({"id": "quiet-pi", "since": first["receipt"]}).json()
    assert alive["receipt"] != first["receipt"] and page()["status"] == "ok"
    assert [g["value"] for g in page()["gauges"]] == [5, 40, 30]
    fuller = say({"id": "quiet-pi", "since": alive["receipt"], "changes": {"disks": [{"mount": "/", "percent": 97}]}})
    assert fuller.json()["status"] == "crit" and page()["status"] == "crit" and page()["info"]["OS"] == "Debian"
    old = say({"id": "quiet-pi", "since": first["receipt"], "changes": {"disks": []}})  # an old receipt: something was missed
    assert old.status_code == 409 and page()["status"] == "crit"
    client.delete("/api/devices/agent:quiet-pi", headers=auth)
    assert say({"id": "quiet-pi", "since": fuller.json()["receipt"]}).status_code == 409  # forgotten: it must start again


def test_reports_are_written_together_and_the_receipt_survives_a_restart(tmp_path):
    from app.store import Store

    store = Store(str(tmp_path))
    kept = reports.with_receipt(FULL)
    for at in range(1, 100):
        store.save_report("agent:quiet-pi", kept, float(at))
    assert store.load_reports() == []  # nothing has worn out the SD card yet
    store.write_reports()
    assert store.load_reports() == [("agent:quiet-pi", kept, 99.0)]
    store.save_report("agent:quiet-pi", kept, 100.0)
    store.remove("agent:quiet-pi")
    assert store.unsaved == {"agent:quiet-pi": (kept, 100.0)} or not store.unsaved


def test_bigger_than_allowed_is_refused_before_it_is_read(client):
    huge = {"id": "quiet-pi", "padding": "x" * 300_000}
    assert client.post("/api/agent/report", headers=TOKEN_HEADER, json=huge).status_code == 413


def test_the_time_since_start_up_keeps_going(client, auth):
    first = client.post("/api/agent/report", headers=TOKEN_HEADER, json={**FULL, "id": "old-pi", "uptime_s": 3600 * 5}).json()
    from app.main import agent_reports
    report, _ = agent_reports["old-pi"]
    agent_reports["old-pi"] = (report, time.time() - 3600)  # as if an hour ago
    client.post("/api/agent/report", headers=TOKEN_HEADER, json={"id": "old-pi", "since": first["receipt"]})
    assert 3600 * 6 <= agent_reports["old-pi"][0]["uptime_s"] < 3600 * 6 + 60
    client.delete("/api/devices/agent:old-pi", headers=auth)
