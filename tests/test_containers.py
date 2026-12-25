"""
Tests for containers: what the agent sends about them (agents/python/boxbeacon_agent.py),
what's made of it (app/containers.py), and where they show.
"""

import time

import pytest

from app import containers
from app.containers import container_id, containers_in, counts, hosts_view, how_it_is, is_container
from app.models import Check, Device, Status
from tests.conftest import TOKEN_HEADER
from tests.test_agent_programs import linux

SENT = [
    {"name": "photos", "image": "photos:2", "state": "running", "health": "unhealthy", "since": 1_800_000_000, "restarts": 0, "exit": None, "group": "media", "addresses": [], "ports": ["2283"], "on_host": False},
    {"name": "adguard", "image": "adguard/adguardhome", "state": "running", "health": "healthy", "since": 1_800_000_000, "restarts": 1, "exit": None, "group": "", "addresses": [], "ports": ["53/udp", "3000"], "on_host": False},
    {"name": "backup", "image": "restic", "state": "exited", "health": "", "since": 1_800_000_000, "restarts": 0, "exit": 0, "group": "", "addresses": [], "ports": [], "on_host": False},
    {"name": "cameras", "image": "frigate", "state": "restarting", "health": "", "since": None, "restarts": 9, "exit": 1, "group": "media",
     "addresses": [{"ip": "192.168.66.50", "mac": "02:42:c0:a8:42:32"}], "ports": [], "on_host": False},
]


# ------------------------------------------------------------------ the agent
def docker(name, state="running", status="Up 3 hours", ident="", networks=None, ports=(), **more):
    """What Docker says about one container."""
    return {"Id": ident or name * 4, "Names": [f"/{name}"], "Image": f"{name}:latest", "State": state, "Status": status, "Ports": list(ports), "Labels": {"com.docker.compose.project": "office", "password": "hunter2"},
            "Command": "run --token=s3cret", "HostConfig": {"NetworkMode": "bridge"}, "NetworkSettings": {"Networks": networks or {}}, **more}


@pytest.fixture
def pretend_docker(monkeypatch):
    """A Docker to ask. Returns the lists to fill in: {"containers", "networks", "details"}, and what was asked."""
    says = {"containers": [], "networks": [{"Name": "bridge", "Driver": "bridge"}, {"Name": "lan", "Driver": "macvlan"}], "details": {}, "asked": []}

    def ask(question):
        """Answer the way Docker does."""
        says["asked"].append(question)
        if question == "/containers/json?all=1":
            return says["containers"]
        if question == "/networks":
            return says["networks"]
        return says["details"].get(question.split("/")[2], {"message": "No such container"})
    monkeypatch.setattr(linux, "ask_docker", ask)
    linux.last_times.clear()
    yield says
    linux.last_times.clear()


def test_what_the_agent_sends_about_a_container(pretend_docker):
    on_lan = {"lan": {"IPAddress": "192.168.66.50", "MacAddress": "02:42:c0:a8:42:32"}, "bridge": {"IPAddress": "172.17.0.4", "MacAddress": "02:42:ac:11:00:04"}}
    pretend_docker["containers"] = [
        docker("web", status="Up 3 hours (healthy)", ident="w" * 64, networks=on_lan,
               ports=[{"PublicPort": 8080, "PrivatePort": 80, "Type": "tcp", "IP": "0.0.0.0"}, {"PublicPort": 8080, "Type": "tcp", "IP": "::"}, {"PublicPort": 53, "Type": "udp", "IP": "0.0.0.0"},
                      {"PublicPort": 9000, "Type": "tcp", "IP": "127.0.0.1"}, {"PrivatePort": 443, "Type": "tcp"}]),
        docker("job", state="exited", status="Exited (2) 5 minutes ago", ident="j" * 64)]
    pretend_docker["details"] = {"w" * 64: {"State": {"StartedAt": "2026-12-23T10:00:00.5Z", "FinishedAt": "0001-01-01T00:00:00Z", "ExitCode": 0}, "RestartCount": 2, "Config": {"Env": ["PASSWORD=hunter2"]}},
                                 "j" * 64: {"State": {"StartedAt": "2026-12-23T09:00:00Z", "FinishedAt": "2026-12-23T09:30:00Z", "ExitCode": 2}, "RestartCount": 0}}
    issues, info, (job, web) = linux.docker_containers()
    assert issues == [{"name": "Docker", "level": "ok", "detail": "1 containers running"}] and info == {"Containers": "1 running / 2 total"}
    assert (web["name"], web["image"], web["state"], web["health"], web["restarts"], web["exit"], web["group"]) == ("web", "web:latest", "running", "healthy", 2, None, "office")
    assert web["ports"] == ["53/udp", "8080"]             # not the one that only this machine can reach, nor one that isn't open
    assert web["addresses"] == [{"ip": "192.168.66.50", "mac": "02:42:c0:a8:42:32"}]  # not its private one inside the machine
    assert web["since"] == linux.docker_time("2026-12-23T10:00:00Z") and (job["exit"], job["since"]) == (2, linux.docker_time("2026-12-23T09:30:00Z"))
    assert "hunter2" not in str((job, web)) and "s3cret" not in str((job, web)), "settings, labels and commands stay on the machine"


def test_the_agent_only_looks_closer_when_something_changed(pretend_docker):
    pretend_docker["containers"] = [docker("web", ident="w" * 64)]
    pretend_docker["details"] = {"w" * 64: {"State": {"StartedAt": "2026-12-23T10:00:00Z"}, "RestartCount": 0}}
    closer = lambda: sum(q.endswith("/json") and "all=1" not in q for q in pretend_docker["asked"])
    linux.docker_containers(), linux.docker_containers()
    assert closer() == 1
    pretend_docker["containers"][0]["Status"] = "Up 4 hours"
    linux.docker_containers()
    assert closer() == 2
    pretend_docker["containers"] = []
    assert linux.docker_containers()[2] == [] and linux.last_times == {}


def test_a_date_docker_never_filled_in():
    assert linux.docker_time("0001-01-01T00:00:00Z") is None and linux.docker_time(None) is None and linux.docker_time("soon") is None


# ------------------------------------------------------------------ making sense of a report
@pytest.mark.parametrize("state, health, end, told", [
    ("running", "", None, ("ok", "Running")), ("running", "healthy", None, ("ok", "Running")), ("running", "unhealthy", None, ("warn", "Unhealthy")), ("running", "starting", None, ("unknown", "Starting")),
    ("restarting", "", 1, ("crit", "Keeps restarting")), ("dead", "", None, ("crit", "Broken")), ("exited", "", 0, ("offline", "Stopped")), ("exited", "", 137, ("offline", "Stopped")),
    ("exited", "", 2, ("offline", "Stopped, error 2")), ("paused", "", None, ("offline", "Paused")), ("created", "", None, ("offline", "Never started")), ("", "", None, ("offline", "Not running"))])
def test_how_a_container_is(state, health, end, told):
    assert how_it_is(state, health, end) == told


def test_containers_are_listed_in_name_order_and_tidied():
    found = containers_in({"containers": SENT})
    assert [c["name"] for c in found] == ["adguard", "backup", "cameras", "photos"]
    assert found[2]["addresses"] == ["192.168.66.50"] and found[2]["macs"] == ["02:42:c0:a8:42:32"] and found[2]["restarts"] == 9
    assert containers_in({}) is None and containers_in({"containers": None}) is None and containers_in({"containers": []}) == []


def test_a_report_can_be_nonsense():
    """Someone may have written the agent themselves."""
    rubbish = [None, 7, "web", {}, {"name": ""}, {"name": "a" * 500, "image": 9, "state": ["x"], "exit": "soon", "since": -5, "restarts": "many", "addresses": "none", "ports": "80"},
               {"name": "b", "addresses": [{"ip": "<b>"}, {"ip": None}, 3, {"ip": "fd00::9", "mac": "zz"}], "ports": ["80", "<script>", 80, "123456", "53/udp"], "on_host": "yes", "group": None}, {"name": "b"}]
    one, two = containers_in({"containers": rubbish})
    assert len(one["name"]) == 80 and one["stage"] == "offline" and one["since"] is None and one["ports"] == [] and one["addresses"] == []
    assert two["addresses"] == ["fd00::9"] and two["macs"] == [] and two["ports"] == ["80", "53/udp"] and two["on_host"] is False


def test_hosts_and_the_checks_that_look_at_a_container():
    host = Device(id="agent:docker1", name="Docker host", category="servers", source="agent", info={"IP": "192.168.66.40", "OS": "Debian 13"}, checks=[])
    page = Device(id="watched:added:a", name="AdGuard web page", category="service", source="watched", info={"URL": "http://192.168.66.40:3000"}, checks=[])
    cam = Device(id="watched:added:c", name="Camera hub", category="service", source="watched", info={"Address": "192.168.66.50"}, checks=[])
    other = Device(id="watched:added:o", name="Another machine", category="service", source="watched", info={"URL": "http://192.168.66.41:3000"}, checks=[])
    rows = lambda stage: [(host, None, None, stage, None, None), *((d, None, None, "ok", None, None) for d in (page, cam, other))]
    (one,) = hosts_view(rows("ok"), {"agent:docker1": {"containers": SENT}, "agent:gone": {"containers": SENT}})
    assert (one["name"], one["address"], one["os"]) == ("Docker host", "192.168.66.40", "Debian 13")
    assert {c["name"]: [x["name"] for x in c["checks"]] for c in one["containers"]} == {"adguard": ["AdGuard web page"], "backup": [], "cameras": ["Camera hub"], "photos": []}
    assert counts([one]) == {"hosts": 1, "all": 4, "bad": 2, "worst": "crit", "machines": [{"id": "agent:docker1", "name": "Docker host", "bad": 2, "worst": "crit"}]}
    # When the machine stops answering, nobody knows how its containers are.
    (gone,) = hosts_view(rows("down"), {"agent:docker1": {"containers": SENT}})
    assert {c["words"] for c in gone["containers"]} == {"Not known"} and counts([gone])["bad"] == 0
    assert hosts_view(rows("ok"), {}) == [] and counts([]) == {"hosts": 0, "all": 0, "bad": 0, "worst": "", "machines": []}


def test_a_containers_id():
    one = container_id("agent:docker1", "web|1")
    assert is_container(one) and not is_container("agent:docker1") and one == f"{containers.START}agent:docker1|web|1"


# ------------------------------------------------------------------ on the pages
@pytest.fixture
def docker_host(client, auth):
    """A Pi with the containers above, and a check on one container's web page."""
    from app import main

    def report(**more):
        """The Pi reports."""
        body = {"id": "docker1", "name": "Docker host", "type": "pi", "ip": "192.168.66.40", "metrics": {}, "disks": [], "containers": SENT,
                "issues": [{"name": "Docker", "level": "crit", "detail": "Restarting: cameras"}], **more}
        assert client.post("/api/agent/report", headers=TOKEN_HEADER, json=body).status_code == 200
        main.network.changed()
    report()
    main.store.devices["watched:added:guard"] = Device(id="watched:added:guard", name="AdGuard web page", category="service", source="watched", info={"URL": "http://192.168.66.40:3000"},
                                                       checks=[Check("Reachable", Status.OK, "3 ms")])
    main.network.changed()
    main.docker1_reports = report
    yield main
    main.store.devices.pop("watched:added:guard", None)
    client.delete("/api/devices/agent:docker1", headers=auth)
    main.network.changed()


def test_the_containers_page_and_the_menu(client, auth, docker_host):
    (host,) = client.get("/api/containers", headers=auth).json()["hosts"]
    assert host["id"] == "agent:docker1" and [c["stage"] for c in host["containers"]] == ["ok", "offline", "crit", "warn"]
    state = client.get("/api/state", headers=auth).json()
    assert state["menu"]["containers"] == {"hosts": 1, "all": 4, "bad": 2, "worst": "crit", "machines": [{"id": "agent:docker1", "name": "Docker host", "bad": 2, "worst": "crit"}]}
    shown = {d["id"]: d for d in state["devices"]}
    assert shown["agent:docker1"]["containers"] == 4 and shown["watched:added:guard"]["containers"] is None
    assert not [d for d in shown if is_container(d)], "a container isn't a device, so it never counts towards how many there are"


def test_an_older_agent_says_nothing_about_containers(client, auth, docker_host):
    docker_host.docker1_reports(containers=None)
    assert client.get("/api/containers", headers=auth).json()["hosts"] == []
    assert next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == "agent:docker1")["containers"] is None


def test_containers_sit_inside_their_machine_on_the_map(client, auth, docker_host):
    gateway = Device(id="unifi:unifi:gate", name="Gateway", category="network", source="unifi:unifi", info={"Model": "UCG Ultra", "IP": "192.168.66.1"}, checks=[Check("Connection", Status.OK, "Online")])
    docker_host.store.devices[gateway.id] = gateway
    docker_host.network.changed()
    drawn = client.get("/api/network/map", headers=auth).json()
    docker_host.store.devices.pop(gateway.id)
    inside = {one for one, about in drawn["about"].items() if about["where"]["to"] == "agent:docker1"}
    # AdGuard's web page stands for its container, so that's there once, on the machine and not out on the internet.
    assert inside == {container_id("agent:docker1", name) for name in ("backup", "cameras", "photos")} | {"watched:added:guard"}
    assert drawn["about"]["watched:added:guard"]["where"]["link"] == "inside" and "adguard" in drawn["about"]["watched:added:guard"]["model"]
    assert drawn["containers"] == 3 and drawn["about"][container_id("agent:docker1", "cameras")]["host"] == "agent:docker1"
    assert drawn["about"]["agent:docker1"]["behind"] == 1, "containers aren't counted as devices that would go too"


def test_the_container_list_needs_a_login(client):
    assert client.get("/api/containers").status_code == 401


def test_a_report_from_a_machine_that_has_gone(client, auth, docker_host):
    docker_host.agent_reports["docker1"] = (docker_host.agent_reports["docker1"][0], time.time() - 3 * 3600)
    docker_host.look_at_agents()
    (host,) = client.get("/api/containers", headers=auth).json()["hosts"]
    assert {c["words"] for c in host["containers"]} == {"Not known"}
