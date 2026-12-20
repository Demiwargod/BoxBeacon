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

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth():
    """The Basic login header for the test username and password."""
    raw = base64.b64encode(b"admin:correct-horse-battery").decode()
    return {"Authorization": f"Basic {raw}"}
