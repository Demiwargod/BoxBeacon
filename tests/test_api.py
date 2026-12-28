"""
Tests for app/main.py - the web server, driven through a fake browser.

Covers the most important promise first: nothing is visible without logging
in. Then agent reports, the dashboard data and forgetting a device.
"""

import re

import pytest

from app import __version__
from tests.conftest import TOKEN_HEADER


# ------------------------------------------------------------------ login is always required
def test_dashboard_needs_login(client):
    assert client.get("/").status_code == 401
    assert client.get("/api/state").status_code == 401


def test_wrong_password_is_refused(client):
    import base64

    bad = base64.b64encode(b"admin:wrong-password").decode()
    assert client.get("/api/state", headers={"Authorization": f"Basic {bad}"}).status_code == 401


def test_dashboard_opens_with_login(client, auth):
    page = client.get("/", headers=auth)
    assert page.status_code == 200
    assert "Box Beacon" in page.text


def test_an_update_never_mixes_old_files_with_new_ones(client, auth, monkeypatch):
    """A browser that had the last version open kept some of its scripts, and used them with the new page, which came up blank."""
    page = client.get("/", headers=auth)
    asked_for = re.findall(r'(?:src|href)="(/static/[^"]+\.(?:js|css)[^"]*)"', page.text)
    assert len(asked_for) > 20 and all(address.endswith(f"?v={__version__}") for address in asked_for)
    assert page.headers["cache-control"] == "no-store"
    monkeypatch.setattr("app.main.__version__", "99.0.0")
    assert not set(asked_for) & set(re.findall(r'"(/static/[^"]+)"', client.get("/", headers=auth).text))


def test_a_browser_asks_before_it_uses_a_file_again(client, auth):
    first = client.get(f"/static/app.js?v={__version__}", headers=auth)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-cache"
    again = client.get("/static/app.js", headers={**auth, "If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.headers["cache-control"] == "no-cache" and not again.content


@pytest.mark.parametrize("file, kind", [("app.js", "text/javascript"), ("style.css", "text/css"), ("logo.svg", "image/svg+xml"), ("fonts/chakra-petch-400.woff2", "font/woff2")])
def test_a_script_is_a_script_whatever_the_computer_says(client, auth, monkeypatch, file, kind):
    """On Windows, another program can say that .js files are plain text. No browser would run them, and the dashboard would be blank."""
    monkeypatch.setattr("starlette.responses.guess_type", lambda *_: ("text/plain", None))
    assert client.get(f"/static/{file}", headers=auth).headers["content-type"].startswith(kind)


def test_health_check_needs_no_login(client):
    assert client.get("/healthz").json()["ok"] is True


def test_only_the_logo_is_public(client):
    assert client.get("/static/logo.svg").status_code == 200
    # The sign-in page carries its own copy of the typeface, so the files can stay behind the login.
    assert client.get("/static/fonts/chakra-petch-400.woff2").status_code == 401
    page = client.get("/auth/signin").text
    assert page.count("data:font/woff2;base64,d09GM") == 2 and "/static/fonts" not in page
    assert client.get("/static/app.js").status_code == 401


def test_setup_page_when_no_password_set(client, monkeypatch):
    monkeypatch.setattr("app.main.UI_PASS", "")
    page = client.get("/")
    assert page.status_code == 503
    assert "needs a login" in page.text


# ------------------------------------------------------------------ agents
def test_agent_with_wrong_token_is_refused(client):
    response = client.post("/api/agent/report", json={"id": "x"}, headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


def test_agent_with_bad_id_is_refused(client):
    response = client.post("/api/agent/report", json={"id": "bad id!"}, headers=TOKEN_HEADER)
    assert response.status_code == 400


def test_agent_report_appears_on_dashboard(client, auth):
    report = {"id": "test-pi", "name": "Test Pi", "type": "pi",
              "metrics": {"cpu_percent": 10, "mem_percent": 20}, "disks": []}
    assert client.post("/api/agent/report", json=report, headers=TOKEN_HEADER).json()["status"] == "ok"

    state = client.get("/api/state", headers=auth).json()
    names = [d["name"] for d in state["devices"]]
    assert "Test Pi" in names
    pi_tab = next(c for c in state["categories"] if c["key"] == "pi")
    assert pi_tab["count"] >= 1


def test_forget_agent(client, auth):
    report = {"id": "old-pc", "type": "windows", "metrics": {}}
    client.post("/api/agent/report", json=report, headers=TOKEN_HEADER)
    assert client.delete("/api/devices/agent:old-pc", headers=auth).json()["ok"] is True
    names = [d["id"] for d in client.get("/api/state", headers=auth).json()["devices"]]
    assert "agent:old-pc" not in names
