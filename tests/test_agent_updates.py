"""
Tests for keeping the agents up to date: app/agent_updates.py, and what Settings → Agents says about it.

What it checks: one agent of each kind goes first, the rest follow only once it
works, a version that doesn't work stops there, and the one thing Box Beacon
hands out is a version number and a fingerprint, never a program or an address.
What it needs: `client` and `auth` from conftest.py, and the agents themselves.
"""

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from app.agent_updates import FILES, FOLDER, WAIT_FOR_THE_FIRST, AgentUpdates, numbers
from tests.conftest import TOKEN_HEADER

OLD = {"agent_version": "secure 1.9.9", "can_update": True}


@pytest.fixture
def updates():
    """Updates switched on, for a Box Beacon called 2.5.0 whose newest Windows agent is the one in the agents folder."""
    return AgentUpdates("2.5.0", lambda: True)


def newest(updates, kind="windows"):
    """A report from an agent that has the newest version."""
    return {"agent_version": f"secure {updates.newest[kind]['version']}", "can_update": True}


def failed(updates, step="try", kind="windows"):
    """A report from an agent the newest version didn't work for."""
    return {**OLD, "update_problem": {"version": updates.newest[kind]["version"], "step": step, "why": "It fell over."}}


def test_versions_are_compared_as_numbers():
    assert numbers("secure 2.0.10") > numbers("mac 2.0.9") > numbers("python 0.2.0") > numbers("rubbish") == numbers(None) == ()


def test_every_agent_says_its_version_the_way_it_is_looked_for(updates):
    for kind, name in FILES.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", updates.newest[kind]["version"]), kind
        assert updates.newest[kind]["sha256"] == hashlib.sha256((FOLDER / name).read_bytes()).hexdigest()


def test_the_offer_is_a_version_and_a_fingerprint_and_nothing_else(updates):
    offer = updates.offer("a", "windows", OLD, {"a": OLD}, now=1.0)
    assert offer == {"release": "2.5.0", **updates.newest["windows"], "again": False}
    assert not any("/" in str(value) or ":" in str(value) for value in offer.values())  # no address: that's built into the agent


def test_one_goes_first_and_the_rest_follow_once_it_works(updates):
    everyone = {"a": OLD, "b": OLD, "c": OLD}
    assert updates.offer("a", "windows", OLD, everyone, now=1000.0)
    assert not updates.offer("b", "windows", OLD, everyone, now=1010.0)
    assert updates.offer("a", "windows", OLD, everyone, now=1060.0)  # it's told again until it's done
    everyone["a"] = newest(updates)
    assert not updates.offer("a", "windows", everyone["a"], everyone, now=1070.0)
    assert updates.offer("b", "windows", OLD, everyone, now=1080.0) and updates.offer("c", "windows", OLD, everyone, now=1080.0)


def test_a_version_that_does_not_work_stops_there(updates):
    everyone = {"a": failed(updates), "b": OLD}
    assert not updates.offer("a", "windows", everyone["a"], everyone, now=1000.0)
    assert not updates.offer("b", "windows", OLD, everyone, now=99999.0)
    words = updates.state("b", "windows", OLD, everyone, {"a": "MO PC"}.get)["words"]
    assert "didn't work on MO PC" in words
    assert updates.state("a", "windows", everyone["a"], everyone, str)["state"] == "failed"
    updates.try_again("a")
    assert updates.offer("a", "windows", everyone["a"], everyone, now=1000.0)["again"] is True
    assert updates.offer("a", "windows", newest(updates), {"a": newest(updates)}, now=1009.0) is None and not updates.again


def test_one_that_cannot_reach_github_does_not_hold_up_the_rest(updates):
    everyone = {"a": failed(updates, "fetch"), "b": OLD}
    assert not updates.offer("a", "windows", everyone["a"], everyone, now=1000.0)
    assert updates.offer("b", "windows", OLD, everyone, now=1000.0)


def test_a_laptop_that_was_closed_does_not_hold_up_the_rest_for_long(updates):
    everyone = {"a": OLD, "b": OLD}
    assert updates.offer("a", "windows", OLD, everyone, now=1000.0)
    assert not updates.offer("b", "windows", OLD, everyone, now=1000.0 + WAIT_FOR_THE_FIRST - 1)
    assert updates.offer("b", "windows", OLD, everyone, now=1000.0 + WAIT_FOR_THE_FIRST + 1)


def test_an_older_problem_is_forgotten_when_a_newer_version_comes(updates):
    report = {**OLD, "update_problem": {"version": "1.9.10", "step": "try", "why": "That was then."}}
    assert updates.offer("a", "windows", report, {"a": report}, now=1000.0)


@pytest.mark.parametrize("report", [{"agent_version": "secure 1.1.2"}, {"agent_version": "python 0.2.0", "in_docker": True}, {"agent_version": "mine 1"}, {}])
def test_agents_that_cannot_are_not_asked(updates, report):
    assert updates.offer("a", "windows", report, {"a": report}, now=1000.0) is None
    assert updates.state("a", "windows", report, {"a": report}, str)["state"] == "by hand"


def test_switched_off_means_off():
    updates = AgentUpdates("2.5.0", lambda: False)
    assert updates.offer("a", "windows", OLD, {"a": OLD}) is None
    assert updates.state("a", "windows", OLD, {"a": OLD}, str)["state"] == "off"


def test_a_later_version_is_left_alone(updates):
    """After Box Beacon has gone back to an older version, agents that had already updated stay as they are."""
    ahead = {"agent_version": "secure 99.0.0", "can_update": True}
    assert updates.offer("a", "windows", ahead, {"a": ahead}) is None and updates.state("a", "windows", ahead, {"a": ahead}, str)["state"] == "newest"


def test_settings_shows_it_and_only_an_admin_changes_it(client, auth):
    report = {"id": "attic-pi", "type": "pi", "agent_version": "python 1.0.0", "can_update": True, "metrics": {}}
    answer = client.post("/api/agent/report", headers=TOKEN_HEADER, json=report).json()
    assert set(answer["update"]) == {"release", "version", "sha256", "again"}
    seen = client.get("/api/agents", headers=auth).json()
    row = next(r for r in seen["linux"] if r["id"] == "agent:attic-pi")
    assert row["agent"]["state"] == "updating" and seen["updates"]["on"] is True
    assert seen["updates"]["by_hand"].startswith("[Net.ServicePointManager]") and "/refs/tags/v" in seen["updates"]["by_hand"]
    assert client.put("/api/agents/updates", json={"on": False}).status_code == 401
    off = client.put("/api/agents/updates", headers=auth, json={"on": False}).json()
    assert off["updates"]["on"] is False
    assert "update" not in client.post("/api/agent/report", headers=TOKEN_HEADER, json=report).json()
    client.put("/api/agents/updates", headers=auth, json={"on": True})
    assert client.post("/api/agents/updates/again", headers=auth, json={"id": "agent:nobody"}).status_code == 404
    assert client.post("/api/agents/updates/again", headers=auth, json={"id": "agent:attic-pi"}).status_code == 200
    client.delete("/api/devices/agent:attic-pi", headers=auth)


def test_an_agent_someone_wrote_is_never_offered_anything(client, auth):
    mine = {"id": "my-own", "agent_version": "backup-script 0.0.1", "can_update": True, "metrics": {}}
    assert "update" not in client.post("/api/agent/report", headers=TOKEN_HEADER, json=mine).json()
    assert all(r["id"] != "agent:my-own" for r in client.get("/api/agents", headers=auth).json()["linux"])
    client.delete("/api/devices/agent:my-own", headers=auth)


def test_a_changed_agent_has_a_new_version():
    """Agents only update when their version goes up, so one that was changed without that would never reach anyone."""
    run = lambda *command: subprocess.run(["git", "-C", str(FOLDER.parent), *command], capture_output=True, text=True)  # noqa: E731
    tags = [t for t in run("tag", "--sort=-creatordate").stdout.split() if re.fullmatch(r"[vV]\d+\.\d+\.\d+", t)]
    if not tags:
        pytest.skip("no releases to compare with here")
    for kind, name in FILES.items():
        released = run("show", f"{tags[0]}:agents/{name}")
        if released.returncode or released.stdout == Path(FOLDER / name).read_text(encoding="utf-8"):
            continue  # new, or not changed since
        before = re.search(r"""^\$?VERSION = ['"]\D*([\d.]+)['"]""", released.stdout, re.MULTILINE | re.IGNORECASE).group(1)
        assert numbers(AgentUpdates("1.0.0", lambda: True).newest[kind]["version"]) > numbers(before), f"{name} changed since {tags[0]}: raise its version"
