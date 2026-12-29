"""
Shared setup for every test (pytest loads this file automatically).

What it does:
    Points Box Beacon at a throw-away data folder, a config file that does not
    exist (so no real UniFi/QNAP/Home Assistant is contacted), and known test
    passwords - BEFORE the app is imported, because app/main.py reads these
    settings the moment it is imported.

What it gives tests:
    `client`  - a fake web browser that talks to the app without a real server
    `auth`    - the login header that client must send
    `switch`  - a pretend network switch that answers questions
    `office`  - Box Beacon watching that switch, with a printer behind it
And, because every test runs on Windows as well:
    `not_on_windows` - a mark for tests of programs that never run there
    `only_us()`      - whether a file is closed to everyone else
"""

import base64
import os
import tempfile

import pytest

# These must be set before `app.main` is imported anywhere.
os.environ["BOXBEACON_CONFIG"] = os.path.join(tempfile.mkdtemp(), "missing.yaml")
os.environ["BOXBEACON_DATA_DIR"] = tempfile.mkdtemp()
os.environ["AGENT_TOKEN"] = "test-agent-token"
os.environ["UI_USERNAME"] = "admin"
os.environ["UI_PASSWORD"] = "correct-horse-battery"

not_on_windows = pytest.mark.skipif(os.name == "nt", reason="it's about a program that never runs on Windows")


def only_us(path) -> bool:
    """True if nobody but Box Beacon can read a file. On Windows that's up to the folder it's in, which tests/real_windows.py looks at."""
    return os.name == "nt" or path.stat().st_mode & 0o777 == 0o600


def _free_port() -> int:
    """A port nothing else is using, so the secure agent port never clashes with a real one."""
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


AGENT_PORT = _free_port()
os.environ["BOXBEACON_AGENT_PORT"] = os.environ["BOXBEACON_AGENT_LISTEN_PORT"] = str(AGENT_PORT)
WALL_PORT = _free_port()
os.environ["BOXBEACON_WALL_PORT"] = os.environ["BOXBEACON_WALL_LISTEN_PORT"] = str(WALL_PORT)
HTTPS_PORT = _free_port()
os.environ["BOXBEACON_HTTPS_PORT"] = os.environ["BOXBEACON_HTTPS_LISTEN_PORT"] = str(HTTPS_PORT)
WALL_HTTPS_PORT = _free_port()
os.environ["BOXBEACON_WALL_HTTPS_PORT"] = os.environ["BOXBEACON_WALL_HTTPS_LISTEN_PORT"] = str(WALL_HTTPS_PORT)

TOKEN_HEADER = {"Authorization": "Bearer test-agent-token"}


@pytest.fixture(scope="session")
def client():
    """A test browser for the whole run. `with` starts and stops the app properly."""
    from fastapi.testclient import TestClient

    from app import main
    from app.outbox import NotSent

    async def nothing_leaves(*_):
        """Tests set up phones and Teams channels, and nothing may ever be sent to one."""
        raise NotSent("Nothing is sent from the tests.")

    async def no_way_out(_place):
        """Nor does any test look at the real internet."""
        return None

    async def nobody_asks():
        """And no real plug is asked whether it's on, every half a minute, while the tests run. They bring pretend ones."""

    main.read_smart_things = nobody_asks
    main.channels.sender, main.internet_record.knocker = nothing_leaves, no_way_out
    main.internet_record.tester = lambda told: (100.0, 20.0)
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def auth():
    """The Basic login header for the test username and password."""
    raw = base64.b64encode(b"admin:correct-horse-battery").decode()
    return {"Authorization": f"Basic {raw}"}


@pytest.fixture
def switch():
    """A pretend switch with a printer, a phone, and something in the shed."""
    from .pretend_switch import PHONE, PRINTER, SHED, PretendSwitch, office_switch

    one = PretendSwitch(office_switch(plugged={PRINTER: 1, PHONE: 2, SHED: 8}))
    yield one
    one.close()


@pytest.fixture
def office(client, auth, switch):
    """Box Beacon watching the pretend switch, with a printer behind it that has an agent."""
    import asyncio

    from app import main
    from app.collectors.switch import SwitchCollector
    from app.snmp import Snmp

    from .pretend_switch import PRINTER

    main.settings.values["switches"]["watch"] = [{"id": "bccf4f000001", "host": "127.0.0.1", "name": "", "snmp": "looking-only"}]
    one = SwitchCollector(main.settings.values["switches"]["watch"][0], main.book, main.cfg, Snmp(timeout=.5, tries=1, port=switch.port))

    async def look():
        """One look at the switch."""
        try:
            return await one.collect()
        finally:
            await one.close()
    main.store.replace_source(one.source, asyncio.run(look()))
    main.scan.macs["192.168.77.60"] = PRINTER
    client.post("/api/agent/report", headers={"Authorization": f"Bearer {main.cfg['agents']['token']}"}, json={"id": "printserver", "name": "Print server", "type": "linux", "ip": "192.168.77.60", "metrics": {}, "disks": []})
    main.network.changed()
    yield main
    client.delete("/api/devices/agent:printserver", headers=auth)
    for told in list(main.settings.values["switches"]["told"]):
        client.delete(f"/api/switches/told:{told['id']}", headers=auth)
    client.delete("/api/switches/switch:bccf4f000001", headers=auth)
    main.scan.macs.pop("192.168.77.60")
    main.settings.values["switches"].update(watch=[], told=[], not_switches=[], named=[], way_out={})
    main.settings.values["behind"] = {"set": {}, "ports": {}}
    main.network.changed()
