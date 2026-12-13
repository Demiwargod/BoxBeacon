"""
Box Beacon - the web server.

Run locally for development:
    BOXBEACON_CONFIG=config/config.yaml BOXBEACON_DATA_DIR=./data uvicorn app.main:app --reload

Endpoints:
    GET    /                     the dashboard
    GET    /api/state            everything the dashboard shows (JSON)
    GET    /api/events           recent colour changes
    POST   /api/agent/report     agents send their data here (needs AGENT_TOKEN)
    DELETE /api/devices/{id}     forget an agent that no longer exists
    GET    /api/settings         what the Settings window shows
    PUT    /api/settings         change a setting (automatic updates on/off)
    POST   /api/updates/check    ask the updater to look for a new version now
    POST   /api/updates/install  ask the updater to install the new version now
    PUT    /api/settings/qnap    save the QNAP login and addresses, and start watching them
    GET    /api/updater/instructions  the updater asks what to do (needs AGENT_TOKEN)
    POST   /api/updater/report   the updater says what it found (needs AGENT_TOKEN)
    GET    /healthz              for Docker / uptime checks

Login: every page needs either the Box Beacon username and password, or a
genuine Cloudflare Access pass when single sign-on is set up (see app/sso.py).
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .agents import ID_PATTERN, build_device
from .collectors import build_collectors
from .collectors.base import Collector
from .collectors.qnap import QNAPCollector
from .config import load_config
from .models import CATEGORIES, Status
from .settings import Settings
from .sso import ACCESS_HEADER, CloudflareAccess
from .store import Store

STATIC = Path(__file__).parent / "static"
MAX_REPORT_BYTES = 256 * 1024

cfg = load_config()
store = Store(cfg["general"]["data_dir"], int(cfg["general"]["event_retention_days"]))
collectors: list[Collector] = build_collectors(cfg)
agent_reports: dict[str, tuple[dict, float]] = {}  # id -> (payload, received time)
settings = Settings(cfg["general"]["data_dir"])
settings_qnaps: list[Collector] = []  # QNAPs added in the Settings window (config.yaml ones are in `collectors`)
collector_tasks: dict[str, asyncio.Task] = {}  # each collector's source -> its running loop


# ------------------------------------------------------------------ background loops
def friendly_error(exc: Exception) -> str:
    """Turn long library errors into something readable on a tile."""
    text = str(exc) or exc.__class__.__name__
    name = exc.__class__.__name__
    if isinstance(exc, asyncio.TimeoutError):
        return "Timed out waiting for a reply"
    if "ConnectError" in name or "ConnectionError" in name or "Connection refused" in text:
        if "refused" in text:
            return "Connection refused - is the host/port right?"
        if "Name or service not known" in text or "getaddrinfo" in text:
            return "Host name not found"
        return "Can't connect - host down or wrong address"
    if "SSLError" in name or "CERTIFICATE_VERIFY_FAILED" in text:
        return "TLS certificate problem - try verify_ssl: false"
    if "HTTPStatusError" in name and getattr(exc, "response", None) is not None:
        return f"HTTP {exc.response.status_code} from {exc.request.url.path}"
    return text[:200]


async def run_collector(collector: Collector) -> None:
    """Run one collector forever, every `interval` seconds."""
    await asyncio.sleep(1)
    while True:
        try:
            devices = await asyncio.wait_for(collector.collect(), timeout=collector.interval)
            store.replace_source(collector.source, devices)
        except Exception as exc:  # never let one broken collector stop the others
            message = friendly_error(exc)
            print(f"[{collector.source}] {message}")
            store.source_failed(collector.source, collector.name, collector.category, message[:200])
        await asyncio.sleep(collector.interval)


async def agent_watchdog() -> None:
    """Re-check agent devices every 30 s so a silent agent turns red."""
    while True:
        for agent_id, (payload, received) in list(agent_reports.items()):
            if f"agent:{agent_id}" in store.devices:
                store.upsert(build_device(agent_id, payload, received, cfg))
        store.prune()
        await asyncio.sleep(30)


def start_collector(collector: Collector) -> None:
    """Start a collector's loop in the background and remember it, so it can be stopped later."""
    collector_tasks[collector.source] = asyncio.create_task(run_collector(collector))


async def apply_qnap_settings() -> None:
    """Stop the QNAPs from Settings, clear their tiles, and start them again with the saved details.

    Runs at start-up and whenever the QNAP part of Settings is saved, so changes
    take effect straight away without restarting Box Beacon.
    """
    for old in settings_qnaps:
        task = collector_tasks.pop(old.source, None)
        if task:
            task.cancel()
        await old.close()
        store.replace_source(old.source, [])  # remove its tiles; they come back if it is still listed
    settings_qnaps.clear()
    in_config = {c.source for c in collectors}
    for entry in settings.qnap_entries():
        collector = QNAPCollector(entry, cfg)
        if collector.source in in_config:
            print(f"[settings] '{entry['name']}' is already in config.yaml; using that one")
            continue
        settings_qnaps.append(collector)
        start_collector(collector)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Bring back agents we knew about before a restart.
    for dev_id, payload, received in store.load_reports():
        agent_id = dev_id.split(":", 1)[1]
        agent_reports[agent_id] = (payload, received)
        store.devices[dev_id] = build_device(agent_id, payload, received, cfg)

    if not cfg["agents"]["token"]:
        print("[agents] WARNING: no AGENT_TOKEN set - agent reports will be refused")
    print(f"[boxbeacon] {len(collectors)} collector(s): {', '.join(c.source for c in collectors) or 'none'}")

    for collector in collectors:
        start_collector(collector)
    await apply_qnap_settings()
    watchdog = asyncio.create_task(agent_watchdog())
    yield
    watchdog.cancel()
    for task in collector_tasks.values():
        task.cancel()
    for collector in collectors + settings_qnaps:
        await collector.close()


app = FastAPI(title="Box Beacon", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)


# ------------------------------------------------------------------ login (always required)
UI_USER = os.environ.get("UI_USERNAME", "")
UI_PASS = os.environ.get("UI_PASSWORD", "")
# Agents and the updater use AGENT_TOKEN instead; healthz is for Docker; the logo is public.
OPEN_PATHS = ("/api/agent/report", "/api/updater/", "/healthz", "/static/logo.svg")
MIN_PASSWORD_LENGTH = 12
SSO = CloudflareAccess.from_env()  # None unless CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD are set

SETUP_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - set a password</title><link rel="icon" type="image/svg+xml" href="/static/logo.svg"></head>
<body style="font-family:system-ui,sans-serif;background:#0E1A2B;color:#F2F2F2;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:520px;padding:32px"><img src="/static/logo.svg" width="64" height="64" alt="Box Beacon logo"><h1>Box Beacon needs a login</h1>
<p>For your security, the dashboard will not open until a login is set up.</p>
<ol><li>Open the <code>.env</code> file next to <code>docker-compose.yml</code>.</li>
<li>Set <code>UI_USERNAME</code> and a <code>UI_PASSWORD</code> of at least 12 characters.</li>
<li>Or set up single sign-on with Cloudflare Access: set <code>CF_ACCESS_TEAM_DOMAIN</code> and <code>CF_ACCESS_AUD</code>.</li>
<li>Run <code>docker compose up -d</code> and reload this page.</li></ol></main></body></html>"""

SSO_ONLY_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - sign in through Cloudflare</title><link rel="icon" type="image/svg+xml" href="/static/logo.svg"></head>
<body style="font-family:system-ui,sans-serif;background:#0E1A2B;color:#F2F2F2;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:520px;padding:32px"><img src="/static/logo.svg" width="64" height="64" alt="Box Beacon logo"><h1>Sign in through Cloudflare</h1>
<p>This Box Beacon uses single sign-on. Open it at its Cloudflare address (the one you set up in Cloudflare Access) and sign in there.</p>
<p>To also allow signing in at this address, set <code>UI_USERNAME</code> and a <code>UI_PASSWORD</code> of at least 12 characters in <code>.env</code>, then run <code>docker compose up -d</code>.</p></main></body></html>"""


def login_configured() -> bool:
    """True when a username and a long-enough password have been set in .env."""
    return bool(UI_USER) and len(UI_PASS) >= MIN_PASSWORD_LENGTH


async def sso_ok(request: Request) -> bool:
    """True when single sign-on is set up and the request carries a genuine Cloudflare pass.

    Checking a pass may need to download Cloudflare's keys the first time, so it
    runs in a background thread rather than holding up every other request.
    """
    token = request.headers.get(ACCESS_HEADER, "")
    if SSO is None or not token:
        return False
    return await asyncio.to_thread(SSO.user, token) is not None


def credentials_ok(header: str) -> bool:
    """Check an HTTP 'Authorization: Basic ...' header against .env.

    The browser sends 'Basic ' + base64("user:password"). We decode it and
    compare with hmac.compare_digest, which takes the same time whether the
    guess is nearly right or totally wrong, so attackers learn nothing from timing.
    """
    if not header.lower().startswith("basic "):
        return False
    try:
        user, _, pw = base64.b64decode(header[6:]).decode().partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(user, UI_USER) and hmac.compare_digest(pw, UI_PASS)


@app.middleware("http")
async def require_login(request: Request, call_next):
    """Every request must be logged in, except agent reports and the health check.

    A request is let in with a genuine Cloudflare Access pass (single sign-on)
    or the Box Beacon username and password. If neither kind of login has been
    set up, show a page explaining how, instead of leaving the dashboard open
    to anyone on the network.
    """
    if request.url.path.startswith(OPEN_PATHS):
        return await call_next(request)
    if not login_configured() and SSO is None:
        return HTMLResponse(SETUP_PAGE, status_code=503)
    if await sso_ok(request):
        return await call_next(request)
    if login_configured() and credentials_ok(request.headers.get("authorization", "")):
        return await call_next(request)
    if not login_configured():
        # Single sign-on only: there is no password to ask for here.
        return HTMLResponse(SSO_ONLY_PAGE, status_code=401)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Box Beacon"'})


# ------------------------------------------------------------------ API
@app.get("/healthz")
async def healthz():
    return {"ok": True, "version": __version__}


@app.get("/api/state")
async def state():
    devices = sorted(store.devices.values(), key=lambda d: (-d.status, d.name.lower()))
    counts = {s.label: 0 for s in Status}
    for d in devices:
        counts[d.status.label] += 1

    categories = []
    for key, label in CATEGORIES.items():
        members = [d for d in devices if d.category == key]
        worst = max((d.status for d in members), default=None)
        categories.append(
            {"key": key, "label": label, "count": len(members), "status": worst.label if worst is not None else None}
        )

    overall = max((d.status for d in devices), default=Status.UNKNOWN)
    return {
        "title": cfg["general"]["title"],
        "version": __version__,
        "generated": time.time(),
        "refresh_seconds": cfg["general"]["refresh_seconds"],
        "overall": overall.label,
        "counts": counts,
        "categories": categories,
        "devices": [d.to_dict() for d in devices],
    }


@app.get("/api/events")
async def events(limit: int = 50):
    return store.events(min(max(limit, 1), 500))


def require_agent_token(request: Request) -> None:
    """Refuse the request unless it carries AGENT_TOKEN, as agents and the updater do."""
    token = cfg["agents"]["token"]
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(supplied, token):
        raise HTTPException(401, "bad or missing agent token")


@app.post("/api/agent/report")
async def agent_report(request: Request):
    require_agent_token(request)
    if int(request.headers.get("content-length") or 0) > MAX_REPORT_BYTES:
        raise HTTPException(413, "report too large")

    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(400, "expected a JSON object")
    agent_id = str(payload.get("id") or payload.get("hostname") or "")
    if not ID_PATTERN.match(agent_id):
        raise HTTPException(400, "id must be 1-64 letters, numbers, dot, dash or underscore")

    received = time.time()
    agent_reports[agent_id] = (payload, received)
    device = build_device(agent_id, payload, received, cfg)
    store.upsert(device)
    store.save_report(device.id, payload, received)
    return {"ok": True, "status": device.status.label}


@app.delete("/api/devices/{dev_id:path}")
async def forget_device(dev_id: str):
    device = store.devices.get(dev_id)
    if not device or not device.removable:
        raise HTTPException(404, "not found, or not an agent")
    agent_reports.pop(dev_id.split(":", 1)[1], None)
    store.remove(dev_id)
    return {"ok": True}


# ------------------------------------------------------------------ settings and updates
def settings_view() -> dict:
    """What the Settings window shows, plus the names of any QNAPs set up in config.yaml."""
    view = settings.public(__version__)
    view["qnap"]["from_config"] = [str(entry.get("name") or entry.get("host")) for entry in cfg.get("qnap") or []]
    return view


@app.get("/api/settings")
async def get_settings():
    return settings_view()


@app.put("/api/settings/qnap")
async def save_qnaps(request: Request):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "expected a JSON object")
    try:
        settings.set_qnaps(body.get("username", ""), body.get("password", ""), body.get("devices", []))
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    await apply_qnap_settings()
    return settings_view()


@app.put("/api/settings")
async def change_settings(request: Request):
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("auto_update"), bool):
        raise HTTPException(400, "send {\"auto_update\": true} or false")
    settings.set_auto_update(body["auto_update"])
    return settings_view()


@app.post("/api/updates/check")
async def check_for_updates():
    settings.request("check")
    return settings_view()


@app.post("/api/updates/install")
async def install_update():
    if not settings.public(__version__)["update_available"]:
        raise HTTPException(409, "no newer version has been found yet - press Check now first")
    settings.request("update")
    return settings_view()


@app.get("/api/updater/instructions")
async def updater_instructions(request: Request):
    require_agent_token(request)
    return settings.instructions(__version__)


@app.post("/api/updater/report")
async def updater_report(request: Request):
    require_agent_token(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "expected a JSON object")
    settings.record_report(body)
    return {"ok": True}


# ------------------------------------------------------------------ the web page
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(ValueError)
async def bad_json(_request: Request, exc: ValueError):
    return JSONResponse({"detail": f"bad request: {exc}"}, status_code=400)
