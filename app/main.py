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
    DELETE /api/settings/qnap    clear the QNAP login and addresses, to start over
    GET    /api/settings/backup  every setting as a Markdown file, without passwords, keys or tokens
    PUT    /api/settings/connection/{unifi|homeassistant}         save a connection and start watching it
    DELETE /api/settings/connection/{unifi|homeassistant}         stop watching it (config.yaml is used again)
    POST   /api/settings/connection/{unifi|homeassistant}/adopt   copy it from config.yaml into Settings
    GET    /api/updater/instructions  the updater asks what to do (needs AGENT_TOKEN)
    POST   /api/updater/report   the updater says what it found (needs AGENT_TOKEN)
    GET    /healthz              for Docker / uptime checks

  Device types (Settings → Device types; see app/device_types.py):
    GET    /api/device-types                what Settings → Device types shows
    PUT    /api/device-types/devices/{id}   choose a device's type, or give it back to automatic
    POST   /api/device-types/rules          add one of your own rules
    DELETE /api/device-types/rules/{n}      remove rule number n (counting from 0)

  Sign-in on site (Settings → Sign-in on site; see app/local_tls.py and app/entra.py):
    GET    /api/signin                the local HTTPS address and Microsoft sign-in, secret left out
    PUT    /api/signin/https          {"enabled": true, "addresses": "192.168.10.50 boxbeacon.local"}
    PUT    /api/signin/entra          {"enabled", "tenant", "client_id", "secret", "allowed"}
    DELETE /api/signin/entra          forget the Entra settings
    GET    /api/signin/certificate    the local CA certificate, to install on PCs and phones
    GET    /auth/signin, /auth/entra/start, /auth/entra/callback, /password-signin, /auth/signout
                                      the sign-in pages (shown before signing in)

  Wall screen (Settings → Wall screen; the screen itself uses its own port, see app/wall.py):
    GET    /api/wall                  what Settings → Wall screen shows
    PUT    /api/wall                  switch it on or off: {"enabled": true}
    PUT    /api/wall/frames           pages allowed to show it inside themselves: {"allowed": ["192.168.10.101:8123"]}
    POST   /api/wall/new-address      replace its secret address, cutting off every screen

  Secure Windows agents (see app/secure_agents.py; the reports themselves use their own port, app/agent_listener.py):
    GET    /api/agents                      what Settings → Windows agents shows
    POST   /api/agents/setup                turn them on: makes the recovery code, shown once
    POST   /api/agents/restore              bring back the agent key from the recovery code
    POST   /api/agents/check-code           check a saved copy of the recovery code is right
    PUT    /api/agents/address              the address PCs use to reach Box Beacon
    POST   /api/agents/pcs                  add a PC: returns its one-time code and install line
    POST   /api/agents/pcs/{id}/code        a fresh one-time code for a PC not installed yet
    PUT    /api/agents/pcs/{id}             rename a PC
    DELETE /api/agents/pcs/{id}             remove a PC and cancel its certificate
    DELETE /api/agents                      start over: forget the agent key and every PC
    GET    /api/enrol/windows    the agent script, for a PC with a valid one-time code
    POST   /api/enrol            a PC joins with its one-time code and certificate request

Login: every page needs the Box Beacon username and password, a genuine
Cloudflare Access pass when single sign-on is set up (see app/sso.py), or, on
the local HTTPS address, a Microsoft Entra session (see app/entra.py). The
sign-in pages under /auth/ are the only pages shown before signing in.
The one page without a login, the view-only wall screen, is not served here
at all: it has its own port, local network only (app/wall.py).
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import os
import time
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .agent_listener import AgentListener, build_app
from .wall import Screens, WallListener, build_wall_app, check_frame_host, wall_view
from .agents import ID_PATTERN, build_device
from .collectors import REGISTRY, build_collectors
from .collectors.base import Collector
from .collectors.qnap import QNAPCollector
from .config import load_config
from .entra import COOKIE, SESSION_SECONDS, EntraSignIn, Sessions, SignInRefused
from .device_types import AREAS, CATALOGUE, MAX_RULES, RULE_FIELDS, TYPES, address_of, area_of, comes_and_goes, short_name, sort_device
from .hardware import build_pc_device
from .local_tls import LocalCertificates
from .port_listener import PortListener
from .models import CATEGORIES, Status, natural_key
from .secure_agents import AgentError, SecureAgents
from .settings import Settings
from .timing import DOWN_CHECKS, STAGE_RANK, scale, stage
from .sso import ACCESS_HEADER, CloudflareAccess
from .store import Store

STATIC = Path(__file__).parent / "static"
WINDOWS_AGENT = Path(__file__).parent.parent / "agents" / "windows" / "boxbeacon-secure-agent.ps1"
MAX_REPORT_BYTES = 256 * 1024

cfg = load_config()
store = Store(cfg["general"]["data_dir"], int(cfg["general"]["event_retention_days"]))
collectors: list[Collector] = build_collectors(cfg)
agent_reports: dict[str, tuple[dict, float]] = {}  # id -> (payload, received time)
settings = Settings(cfg["general"]["data_dir"])
running: list[Collector] = []  # every collector running now: config.yaml's and Settings'
collector_tasks: dict[str, asyncio.Task] = {}  # each collector's source -> its running loop
qnap_clashes: list[str] = []  # Settings QNAPs not used because config.yaml has one with the same name

# Secure Windows agents. Inside Docker the agent port is always 8443; BOXBEACON_AGENT_PORT
# is the port PCs use on your network, which docker-compose.yml maps to it.
secure = SecureAgents(cfg["general"]["data_dir"], int(os.environ.get("BOXBEACON_AGENT_PORT") or 8443))
pc_reports: dict[str, tuple[dict, float]] = {}  # PC id -> (its last report, when it arrived)


def store_pc_report(pc: dict, payload: dict, received: float) -> str:
    """A report arrived on the agent port: update the PC's card and remember the report."""
    secure.record_report(pc, payload, received)
    pc_reports[pc["id"]] = (payload, received)
    device = build_pc_device(pc, payload, received, cfg)
    store.upsert(device)
    store.save_report(device.id, payload, received)
    return device.status.label


listener = AgentListener(secure, build_app(secure, store_pc_report),
                         port=int(os.environ.get("BOXBEACON_AGENT_LISTEN_PORT") or 8443))

# The wall screen. Inside Docker its port is always 8082; BOXBEACON_WALL_PORT is the
# port screens use on your network, which docker-compose.yml maps to it.
screens = Screens()
wall_app = build_wall_app(lambda: settings.wall_secret(), lambda: wall_view(state_payload()), screens,
                          lambda: settings.values["wall"]["frame_from"])
wall_listener = WallListener(wall_app, port=int(os.environ.get("BOXBEACON_WALL_LISTEN_PORT") or 8082))
# The same wall screen over HTTPS (8445 inside Docker), for pages opened at an https://
# address, such as Home Assistant, which browsers won't let show a plain http:// page.
# It uses the local HTTPS certificate, so it only opens while that is switched on.
wall_https_listener = WallListener(wall_app, port=int(os.environ.get("BOXBEACON_WALL_HTTPS_LISTEN_PORT") or 8445),
                                   name="wall-https", env_hint="BOXBEACON_WALL_HTTPS_PORT")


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
        for pc_id, (payload, received) in list(pc_reports.items()):
            pc = secure.pcs().get(pc_id)
            if pc:
                store.upsert(build_pc_device(pc, payload, received, cfg))
        store.prune()
        record_areas()
        await asyncio.sleep(30)


def classified(now: float | None = None) -> list[tuple]:
    """Every device in name order, with its type (and why), area and stage on the overview."""
    now = now or time.time()
    rows = []
    for device in sorted(store.devices.values(), key=lambda d: natural_key(d.name)):
        kind = sort_device(device, settings.values["device_types"])
        since, crit_since = store.problem_times(device.id)
        st = stage(device, crit_since, now, cfg["timing"], comes_and_goes(kind.type))
        if st == "offline":
            since = store.offline_since(device.id)
        rows.append((device, kind, area_of(kind.type), st, since, crit_since))
    return rows


def may_be_off(device) -> bool:
    """True for a device people switch off (a PC, laptop, phone or tablet), going by its type in Settings."""
    return comes_and_goes(sort_device(device, settings.values["device_types"]).type)


store.may_be_off = may_be_off


def offline_card(shown: dict) -> dict:
    """How an offline PC or phone is shown: its last known readings, but "not answering" in grey, not red."""
    checks = [{**c, "status": "offline"} if c["status"] == "crit" and c["name"].casefold() in DOWN_CHECKS else c
              for c in shown["checks"]]
    missing = next((c["detail"] for c in checks if c["status"] == "offline"), "")
    return {**shown, "status": "offline", "checks": checks, "summary": missing or "Switched off or away"}


def record_areas(now: float | None = None) -> None:
    """Note the worst colour in each area for the 24-hour bars. Offline PCs and phones don't count."""
    worst: dict[str, int] = {}
    for _, _, area, st, _, _ in classified(now):
        worst[area] = max(worst.get(area, 0), STAGE_RANK[st])
    if worst:
        store.record_areas(worst, now)


def start_collector(collector: Collector) -> None:
    """Start a collector's loop in the background and remember it, so it can be stopped later."""
    collector_tasks[collector.source] = asyncio.create_task(run_collector(collector))


def wanted_collectors() -> list[Collector]:
    """The collectors that should be running, from config.yaml and Settings together.

    A UniFi or Home Assistant connection set up in Settings takes the place of
    the config.yaml one, so the same thing is never watched twice. QNAPs from
    Settings run alongside any in config.yaml, unless a name is used by both.
    """
    from_settings = settings.connection_entries()
    replaced = {kind for kind, _ in from_settings}
    wanted = [c for c in collectors if c.kind not in replaced]
    for kind, entry in from_settings:
        wanted.append(REGISTRY[kind](entry, cfg))
    taken = {c.source for c in wanted}
    qnap_clashes.clear()
    for entry in settings.qnap_entries():
        collector = QNAPCollector(entry, cfg)
        if collector.source in taken:
            print(f"[settings] '{entry['name']}' is already in config.yaml; using that one")
            qnap_clashes.append(entry["name"])  # shown as a warning in Settings
            continue
        taken.add(collector.source)
        wanted.append(collector)
    return wanted


async def apply_settings() -> None:
    """Start and stop collectors to match config.yaml and Settings.

    Runs at start-up and whenever a connection in Settings is saved, so changes
    take effect straight away without restarting Box Beacon. Tiles of anything
    no longer watched are removed.
    """
    wanted = wanted_collectors()
    wanted_sources = {c.source for c in wanted}
    for old in running:
        if old in wanted:
            continue  # a config.yaml collector that carries on unchanged
        task = collector_tasks.pop(old.source, None)
        if task:
            task.cancel()
        if old not in collectors:
            await old.close()  # built from Settings; a fresh one is made each time
        if old.source not in wanted_sources:
            store.replace_source(old.source, [])
    for collector in wanted:
        if collector not in running:
            start_collector(collector)
    running[:] = wanted


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Bring back agents we knew about before a restart.
    for dev_id, payload, received in store.load_reports():
        kind, _, agent_id = dev_id.partition(":")
        if kind == "agent":
            agent_reports[agent_id] = (payload, received)
            store.devices[dev_id] = build_device(agent_id, payload, received, cfg)
        elif kind == "pc" and agent_id in secure.pcs():  # a removed PC's last report is left out
            pc_reports[agent_id] = (payload, received)
            store.devices[dev_id] = build_pc_device(secure.pcs()[agent_id], payload, received, cfg)

    if not cfg["agents"]["token"]:
        print("[agents] WARNING: no AGENT_TOKEN set - agent reports will be refused")
    print(f"[boxbeacon] {len(collectors)} collector(s): {', '.join(c.source for c in collectors) or 'none'}")

    await apply_settings()
    await listener.start()
    await start_https()  # also opens the wall screen's ports, when it's switched on
    watchdog = asyncio.create_task(agent_watchdog())
    renewer = asyncio.create_task(https_watch())
    yield
    watchdog.cancel()
    renewer.cancel()
    await listener.stop()
    await wall_listener.stop()
    await wall_https_listener.stop()
    await https_listener.stop()
    for task in collector_tasks.values():
        task.cancel()
    for collector in set(collectors + running):
        await collector.close()


app = FastAPI(title="Box Beacon", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)

# ------------------------------------------------------------------ local HTTPS and Microsoft Entra
# The same dashboard, over HTTPS on the local network (needed for Microsoft sign-in).
# Inside Docker its port is always 8444; BOXBEACON_HTTPS_PORT is the port people type.
certificates = LocalCertificates(cfg["general"]["data_dir"])
https_listener = PortListener(app, port=int(os.environ.get("BOXBEACON_HTTPS_LISTEN_PORT") or 8444),
                              name="https", env_hint="BOXBEACON_HTTPS_PORT")
sessions = Sessions()
entra: EntraSignIn | None = None  # set by apply_entra() when sign-in with Microsoft is switched on


def apply_entra() -> None:
    """Use the Entra settings saved in Settings; everyone signed in with Microsoft is signed out."""
    global entra
    saved = settings.values["entra"]
    entra = (EntraSignIn(saved["tenant"], saved["client_id"], saved["secret"], saved["allowed"])
             if settings.entra_ready() else None)
    sessions.close_all()


async def start_https() -> None:
    """Open (or close) the local HTTPS port to match Settings, with a current certificate.

    The wall screen's ports are opened or closed here too, because its HTTPS port
    uses the same certificate.
    """
    https = settings.values["https"]
    tls = None
    if https["enabled"] and https["addresses"]:
        try:
            tls = await asyncio.to_thread(certificates.context, https["addresses"])
        except (OSError, ValueError) as problem:
            await https_listener.stop()
            https_listener.problem = f"The certificate couldn't be made ({problem}). Check the data folder can be written."
        else:
            await https_listener.start(tls)
    else:
        await https_listener.stop()
        https_listener.problem = ""
    apply_entra()
    await start_wall(tls)


async def start_wall(tls=None) -> None:
    """Open the wall screen's ports to match Settings: plain always, HTTPS when there's a certificate."""
    if not settings.values["wall"]["enabled"]:
        await wall_listener.stop()
        await wall_https_listener.stop()
        return
    if not wall_listener.running:
        await wall_listener.start()
    if tls is not None:
        await wall_https_listener.start(tls)  # restarted, so a renewed certificate is used
    else:
        await wall_https_listener.stop()
        wall_https_listener.problem = ""


async def https_watch() -> None:
    """Once an hour, replace the certificate if it's within 30 days of running out."""
    while True:
        await asyncio.sleep(3600)
        https = settings.values["https"]
        if https["enabled"] and certificates.needs_new(https["addresses"]):
            await start_https()


# ------------------------------------------------------------------ login (always required)
UI_USER = os.environ.get("UI_USERNAME", "")
UI_PASS = os.environ.get("UI_PASSWORD", "")
# Agents and the updater use AGENT_TOKEN instead; a PC joining uses its one-time code;
# healthz is for Docker; the logo is public.
OPEN_PATHS = ("/api/agent/report", "/api/updater/", "/api/enrol", "/healthz", "/static/logo.svg")
# The sign-in pages themselves: they can't need a login to show (see "sign-in pages" below).
SIGNIN_PATHS = ("/auth/signin", "/auth/entra/start", "/auth/entra/callback", "/password-signin", "/auth/signout")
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


async def sso_user(request: Request) -> str | None:
    """The signed-in person's email when the request carries a genuine Cloudflare pass, else None.

    Checking a pass may need to download Cloudflare's keys the first time, so it
    runs in a background thread rather than holding up every other request.
    """
    token = request.headers.get(ACCESS_HEADER, "")
    if SSO is None or not token:
        return None
    return await asyncio.to_thread(SSO.user, token)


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
    if request.url.path.startswith(OPEN_PATHS) or request.url.path in SIGNIN_PATHS:
        return await call_next(request)
    if not login_configured() and SSO is None and entra is None:
        return HTMLResponse(SETUP_PAGE, status_code=503)
    # Remember who signed in, and how, so the dashboard can show it.
    email = await sso_user(request)
    if email:
        request.state.user = {"name": email, "via": "Cloudflare"}
        return await call_next(request)
    signed_in = sessions.who(request.cookies.get(COOKIE, "")) if request.url.scheme == "https" else None
    if signed_in:
        # A cookie is sent by the browser on its own, so a change must come from a Box Beacon page,
        # not from another site the person happens to have open.
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin != f"https://{request.url.netloc}":
            return JSONResponse({"detail": "Refused: that request came from another site."}, status_code=403)
        request.state.user = {"name": signed_in, "via": "Microsoft"}
        return await call_next(request)
    if login_configured() and credentials_ok(request.headers.get("authorization", "")):
        request.state.user = {"name": UI_USER, "via": "password"}
        return await call_next(request)
    if entra is not None and request.url.scheme == "https":
        # Microsoft sign-in is on here: pages go to the sign-in page; the dashboard's data asks it to reload.
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Signed out. Reload the page to sign in again."}, status_code=401)
        then = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/auth/signin?{urlencode({'then': then})}", status_code=303)
    if not login_configured():
        # Single sign-on only: there is no password to ask for here.
        return HTMLResponse(SSO_ONLY_PAGE, status_code=401)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Box Beacon"'})


# ------------------------------------------------------------------ sign-in pages
def signin_page(title: str, message: str, button: str = "", status: int = 200) -> HTMLResponse:
    """A small branded page for signing in, signing out, or saying why sign-in didn't work."""
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - {escape(title)}</title>
<link rel="icon" type="image/svg+xml" href="/static/logo.svg"></head>
<body style="font-family:system-ui,sans-serif;background:#0E1A2B;color:#F2F2F2;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:460px;padding:32px;text-align:center"><img src="/static/logo.svg" width="72" height="72" alt="Box Beacon logo">
<h1 style="font-size:26px">{escape(title)}</h1>{message}{button}
<p style="color:#9fb0c6;font-size:13px;margin-top:28px">Box Beacon · Produced by Demi War Gods Software</p></main></body></html>"""
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


BUTTON = ('<p><a href="{href}" style="display:inline-block;background:#F5B400;color:#0E1A2B;font-weight:700;'
          'text-decoration:none;padding:12px 22px;border-radius:10px;font-size:16px">{text}</a></p>')


def safe_then(then: str) -> str:
    """Only ever go back to a page on this Box Beacon, never to another site."""
    return then if then.startswith("/") and not then.startswith("//") and not then.startswith("/auth/") else "/"


@app.get("/auth/signin")
async def signin(then: str = "/"):
    """The sign-in page on the local HTTPS address: Microsoft, or the Box Beacon password."""
    if entra is None:
        return RedirectResponse(safe_then(then), status_code=303)
    password = (f'<p><a href="/password-signin?{urlencode({"then": safe_then(then)})}" style="color:#DCE6F2">'
                "Use the Box Beacon password instead</a></p>") if login_configured() else ""
    return signin_page("Sign in to Box Beacon", "<p>Sign in with your Microsoft work account.</p>",
                       BUTTON.format(href=f"/auth/entra/start?{urlencode({'then': safe_then(then)})}",
                                     text="Sign in with Microsoft") + password)


@app.get("/auth/entra/start")
async def entra_start(request: Request, then: str = "/"):
    """Off to Microsoft's sign-in page."""
    if entra is None or request.url.scheme != "https":
        return signin_page("Microsoft sign-in isn't on here",
                           "<p>Open Box Beacon at its local HTTPS address, or switch on Microsoft sign-in in "
                           "Settings → Sign-in on site.</p>", status=404)
    return RedirectResponse(entra.start(f"https://{request.url.netloc}/auth/entra/callback", safe_then(then)),
                            status_code=303)


@app.get("/auth/entra/callback")
async def entra_callback(code: str = "", state: str = "", error: str = "", error_description: str = ""):
    """Back from Microsoft: check the pass, then give this browser a session."""
    again = BUTTON.format(href="/auth/signin", text="Try again")
    if entra is None:
        return signin_page("Microsoft sign-in isn't on here",
                           "<p>It may have just been switched off in Settings.</p>", status=404)
    if error:
        reason = (error_description or error).split("\r")[0].split("\n")[0][:200]
        return signin_page("Sign-in didn't work", f"<p>Microsoft said: {escape(reason)}</p>"
                           "<p>If you weren't given access, ask your administrator to assign you to the Box Beacon "
                           "app in Microsoft Entra.</p>", again, status=401)
    try:
        email, then = await entra.finish(code, state)
    except SignInRefused as problem:
        return signin_page("Sign-in didn't work", f"<p>{escape(str(problem))}</p>", again, status=401)
    response = RedirectResponse(safe_then(then), status_code=303)
    response.set_cookie(COOKIE, sessions.open(email), max_age=SESSION_SECONDS, httponly=True, secure=True,
                        samesite="lax", path="/")
    print(f"[entra] {email} signed in")
    return response


@app.get("/password-signin")
async def password_signin(request: Request, then: str = "/"):
    """Sign in with the Box Beacon password: the browser asks for it, then you're taken back."""
    if login_configured() and credentials_ok(request.headers.get("authorization", "")):
        return RedirectResponse(safe_then(then), status_code=303)
    if not login_configured():
        return signin_page("No password here", "<p>This Box Beacon has no password set. Sign in with Microsoft.</p>",
                           BUTTON.format(href="/auth/signin", text="Back"), status=404)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Box Beacon"'})


@app.get("/auth/signout")
async def signout(request: Request):
    """Sign this browser out of its Microsoft session."""
    sessions.close(request.cookies.get(COOKIE, ""))
    response = signin_page("Signed out", "<p>You've been signed out of Box Beacon.</p>",
                           BUTTON.format(href="/auth/signin", text="Sign in again"))
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


# ------------------------------------------------------------------ API
@app.get("/healthz")
async def healthz():
    return {"ok": True, "version": __version__}


def areas_view(rows: list[tuple], now: float) -> list[dict]:
    """The top row of tabs (areas) and the row below (types), with how many devices and the worst colour.

    Only areas and types that have something in them are listed, so nobody sees an empty tab.
    """
    order = {stage_name: rank for stage_name, rank in STAGE_RANK.items()}
    history = store.area_history(list(AREAS), now)
    out = []
    for area_key, (area_label, area_icon) in AREAS.items():
        members = [r for r in rows if r[2] == area_key]
        if not members:
            continue
        types = []
        for type_key, (type_label, type_area, type_icon) in TYPES.items():
            inside = [r for r in members if r[1].type == type_key]
            if type_area == area_key and inside:
                types.append({"key": type_key, "label": type_label, "icon": type_icon, "count": len(inside),
                              "worst": max((r[3] for r in inside), key=order.get)})
        slots = history.get(area_key, [])
        recorded = [rank for rank in slots if rank is not None]
        uptime = round(100 * sum(rank < STAGE_RANK["crit"] for rank in recorded) / len(recorded), 1) if recorded else None
        out.append({"key": area_key, "label": area_label, "icon": area_icon, "count": len(members),
                    "worst": max((r[3] for r in members), key=order.get), "types": types,
                    "history": slots, "uptime": uptime})
    return out


@app.get("/api/state")
async def state(request: Request):
    """Everything the dashboard shows, and who is signed in."""
    return {**state_payload(), "user": getattr(request.state, "user", None)}


def state_payload() -> dict:
    """Everything the dashboard shows. The wall screen shows a trimmed copy (app/wall.py)."""
    # Name order everywhere (NAS1, NAS2 ... NAS10), so tiles and cards stay put as statuses change.
    now = time.time()
    rows = classified(now)
    devices = [r[0] for r in rows]
    # A PC or phone that's off isn't a problem, so it's counted on its own and left out of the worst colours.
    off = {r[0].id for r in rows if r[3] == "offline"}
    counts = {**{s.label: 0 for s in Status}, "offline": len(off)}
    for d in devices:
        if d.id not in off:
            counts[d.status.label] += 1

    categories = []
    for key, label in CATEGORIES.items():
        members = [d for d in devices if d.category == key]
        worst = max((d.status for d in members if d.id not in off), default=None)
        categories.append(
            {"key": key, "label": label, "count": len(members), "status": worst.label if worst is not None else None}
        )

    overall = max((d.status for d in devices if d.id not in off), default=Status.OK if off else Status.UNKNOWN)
    return {
        "title": cfg["general"]["title"],
        "version": __version__,
        "generated": time.time(),
        "refresh_seconds": cfg["general"]["refresh_seconds"],
        "overall": overall.label,
        "counts": counts,
        "categories": categories,
        "areas": areas_view(rows, now),
        "stages": {name: sum(r[3] == name for r in rows) for name in STAGE_RANK},
        "timing": cfg["timing"],
        "devices": [
            {**(offline_card(device.to_dict()) if st == "offline" else device.to_dict()), "type": kind.type, "type_label": TYPES[kind.type][0], "short": short_of(device),
             "area": area, "stage": st,
             "since": since, "scale": scale(st, crit_since, now, cfg["timing"]), "down": st == "down"}
            for device, kind, area, st, since, crit_since in rows
        ],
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
    """What the Settings window shows, plus what config.yaml has for each kind of connection.

    For config.yaml's UniFi and Home Assistant only the address and the kind of
    sign-in are shown, never a key, token or password.
    """
    view = settings.public(__version__)
    view["qnap"]["from_config"] = [str(entry.get("name") or entry.get("host")) for entry in cfg.get("qnap") or []]
    view["qnap"]["clashes"] = list(qnap_clashes)
    for kind in ("unifi", "homeassistant"):
        entries = cfg.get(kind) or []
        view[kind]["from_config"] = [
            {"name": str(e.get("name") or kind), "url": str(e.get("url", "")),
             "sign_in": "API key" if e.get("api_key") else "username and password" if e.get("username") else "token" if e.get("token") else "none"}
            for e in entries
        ]
    return view


CONNECTION_FIELDS = {"unifi": ("url", "api_key", "username", "password", "site"), "homeassistant": ("url", "token")}


@app.put("/api/settings/connection/{kind}")
async def save_connection(kind: str, request: Request):
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "expected a JSON object")
    values = {field: str(body.get(field) or "") for field in CONNECTION_FIELDS[kind]}
    if kind == "homeassistant":
        # What counts as a problem: passed on as given, and checked in settings.py.
        values.update({k: body[k] for k in ("unavailable", "errors", "warn_on_updates", "ignore") if k in body})
    try:
        settings.set_unifi(**values) if kind == "unifi" else settings.set_homeassistant(**values)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    await apply_settings()
    return settings_view()


@app.delete("/api/settings/qnap")
async def clear_qnaps():
    """Forget the QNAP login and every address, to start over."""
    settings.forget("qnap")
    await apply_settings()
    return settings_view()


@app.get("/api/settings/backup")
async def settings_backup():
    """Download every setting as a Markdown file. Passwords, keys and tokens are never in it."""
    replaced = {kind for kind, _ in settings.connection_entries()}
    note = lambda kind: " (not used: Settings replaces it)" if kind in replaced else ""  # noqa: E731
    from_config = {
        "UniFi": [f"{e.get('url', '')}{note('unifi')}" for e in cfg.get("unifi") or []],
        "Home Assistant": [f"{e.get('url', '')}{note('homeassistant')}" for e in cfg.get("homeassistant") or []],
        "QNAP": [f"{e.get('name') or e.get('host')} ({e.get('host')})" for e in cfg.get("qnap") or []],
    }
    now = time.time()
    names = {dev_id: device.name for dev_id, device in store.devices.items()}
    text = settings.backup_markdown(__version__, now, {k: v for k, v in from_config.items() if v}, names)
    filename = f"Box Beacon settings {time.strftime('%Y-%m-%d', time.localtime(now))}.md"
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.delete("/api/settings/connection/{kind}")
async def forget_connection(kind: str):
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    settings.forget(kind)
    await apply_settings()
    return settings_view()


@app.post("/api/settings/connection/{kind}/adopt")
async def adopt_connection(kind: str):
    """Copy the config.yaml connection into Settings, so it can be managed from there."""
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    entries = cfg.get(kind) or []
    if not entries:
        raise HTTPException(404, "config.yaml has no such connection to copy")
    try:
        settings.adopt(kind, entries[0])
    except ValueError as problem:
        raise HTTPException(400, f"The config.yaml settings could not be used: {problem}")
    await apply_settings()
    return settings_view()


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
    await apply_settings()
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


# ------------------------------------------------------------------ device types
def short_of(device) -> str:
    """The short name in a device's bubble: yours from Settings, or Box Beacon's own."""
    return settings.values["device_types"].get("short", {}).get(device.id) or short_name(device.name)


def device_types_view() -> dict:
    """What Settings → Device types shows: every device with its type and why, the lists, and your rules."""
    chosen = settings.values["device_types"]["assign"]
    devices = []
    for device, kind, area, _, _, _ in classified():
        devices.append({"id": device.id, "name": device.name, "type": kind.type, "how": kind.how, "sure": kind.sure,
                        "chosen": device.id in chosen, "area": area, "address": address_of(device),
                        "short": short_of(device), "short_auto": short_name(device.name),
                        "short_chosen": device.id in settings.values["device_types"].get("short", {}),
                        "model": device.info.get("Model", "")})
    return {
        "areas": [{"key": k, "label": label, "icon": icon} for k, (label, icon) in AREAS.items()],
        "types": [{"key": k, "label": label, "area": area, "icon": icon} for k, (label, area, icon) in TYPES.items()],
        "catalogue": [{k: entry[k] for k in ("maker", "examples", "type", "how")} for entry in CATALOGUE],
        "rule_fields": RULE_FIELDS,
        "rules": settings.values["device_types"]["rules"],
        "devices": devices,
    }


@app.get("/api/device-types")
async def get_device_types():
    return device_types_view()


@app.put("/api/device-types/devices/{dev_id:path}")
async def choose_device_type(dev_id: str, request: Request):
    """Put a device in a type of your choice, and/or give it a short name for its bubble.

    {"type": "camera"} or "auto" for automatic sorting; {"short": "MO PC"} or "" for the automatic short name.
    """
    body = await json_object(request)
    saved = settings.values["device_types"]
    if dev_id not in store.devices and dev_id not in saved["assign"] and dev_id not in saved.get("short", {}):
        raise HTTPException(404, "That device isn't there any more. Close Settings and open it again.")
    if "type" not in body and "short" not in body:
        raise HTTPException(400, 'Send {"type": "camera"} and/or {"short": "MO PC"}.')
    try:
        if "short" in body:
            settings.set_short_name(dev_id, body.get("short"))
        if "type" in body:
            settings.set_device_type(dev_id, body.get("type"), TYPES)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return device_types_view()


@app.post("/api/device-types/rules")
async def add_device_type_rule(request: Request):
    body = await json_object(request)
    try:
        settings.add_type_rule(str(body.get("field", "")), str(body.get("value", "")), str(body.get("type", "")),
                               RULE_FIELDS, TYPES, MAX_RULES)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return device_types_view()


@app.delete("/api/device-types/rules/{index}")
async def remove_device_type_rule(index: int):
    try:
        settings.remove_type_rule(index)
    except ValueError as problem:
        raise HTTPException(404, str(problem))
    return device_types_view()


# ------------------------------------------------------------------ secure Windows agents
def agents_view() -> dict:
    """What Settings → Windows agents shows, including whether the agent port is open."""
    view = secure.view(listener.status())
    view["stale_seconds"] = float(cfg["agents"].get("stale_minutes", 5)) * 60  # when a quiet PC counts as not reporting
    return view


async def json_object(request: Request) -> dict:
    """The request's JSON, or a 400 if it isn't a JSON object."""
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "expected a JSON object")
    return body


def agent_problem(problem: AgentError) -> HTTPException:
    """Turn a problem from app/secure_agents.py into an answer for the browser or the PC."""
    return HTTPException(problem.status, str(problem))


@app.get("/api/agents")
async def get_agents():
    return agents_view()


@app.post("/api/agents/setup")
async def set_up_agents():
    """Turn on secure agents. The recovery code is in this answer and nowhere else, ever."""
    try:
        code = secure.set_up()
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()
    return {**agents_view(), "recovery_code": code}


@app.post("/api/agents/restore")
async def restore_agents(request: Request):
    body = await json_object(request)
    try:
        secure.restore(str(body.get("code", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()
    return agents_view()


@app.post("/api/agents/check-code")
async def check_recovery_code(request: Request):
    """Say whether a saved copy of the recovery code is the right one. Never reveals the code."""
    body = await json_object(request)
    return {"matches": secure.check_code(str(body.get("code", "")))}


@app.put("/api/agents/address")
async def set_agent_address(request: Request):
    body = await json_object(request)
    try:
        secure.set_address(str(body.get("address", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()  # the certificate now names the new address
    return agents_view()


@app.post("/api/agents/pcs")
async def add_pc(request: Request):
    """Add a PC. Its one-time code and install line are in this answer only."""
    body = await json_object(request)
    try:
        pc, code = secure.add_pc(str(body.get("name", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    return {**agents_view(), "added": {"id": pc["id"], "name": pc["name"], "code": code,
                                       "install_line": secure.install_line(code)}}


@app.post("/api/agents/pcs/{pc_id}/code")
async def new_pc_code(pc_id: str):
    try:
        code = secure.new_code(pc_id)
    except AgentError as problem:
        raise agent_problem(problem)
    pc = secure.pcs()[pc_id]
    return {**agents_view(), "added": {"id": pc_id, "name": pc["name"], "code": code,
                                       "install_line": secure.install_line(code)}}


@app.put("/api/agents/pcs/{pc_id}")
async def rename_pc(pc_id: str, request: Request):
    body = await json_object(request)
    try:
        pc = secure.rename(pc_id, str(body.get("name", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    if pc_id in pc_reports:  # show the new name on its card straight away
        store.upsert(build_pc_device(pc, *pc_reports[pc_id], cfg))
    return agents_view()


@app.delete("/api/agents/pcs/{pc_id}")
async def remove_pc(pc_id: str):
    """Remove a PC: its certificate is cancelled at once, and its card goes."""
    try:
        secure.remove(pc_id)
    except AgentError as problem:
        raise agent_problem(problem)
    pc_reports.pop(pc_id, None)
    store.remove(f"pc:{pc_id}")
    return agents_view()


@app.delete("/api/agents")
async def start_agents_over():
    """Forget the agent key and every PC. Every PC must be installed again."""
    await listener.stop()
    for pc_id in list(secure.pcs()):
        pc_reports.pop(pc_id, None)
        store.remove(f"pc:{pc_id}")
    secure.start_over()
    return agents_view()


@app.get("/api/enrol/windows")
async def windows_agent_script(request: Request):
    """The Windows agent, for a PC holding a valid one-time code (checked here, used up at enrolment)."""
    try:
        secure.find_waiting(request.headers.get("x-enrol-code", ""))
    except AgentError as problem:
        raise agent_problem(problem)
    return PlainTextResponse(WINDOWS_AGENT.read_text(encoding="utf-8"), media_type="text/plain; charset=utf-8")


@app.post("/api/enrol")
async def enrol_pc(request: Request):
    """A PC joins: it sends its one-time code and a certificate request for the key it made itself."""
    if int(request.headers.get("content-length") or 0) > 64 * 1024:
        raise HTTPException(413, "request too large")
    body = await json_object(request)
    try:
        return secure.enrol(str(body.get("code", "")), body.get("csr", ""), str(body.get("hostname", "")))
    except AgentError as problem:
        raise agent_problem(problem)


# ------------------------------------------------------------------ the web page
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(ValueError)
async def bad_json(_request: Request, exc: ValueError):
    return JSONResponse({"detail": f"bad request: {exc}"}, status_code=400)


# ------------------------------------------------------------------ wall screen (Settings)
def home_assistant_host() -> str:
    """Home Assistant's address and port from Settings, offered as a page allowed to show the wall screen."""
    try:
        return check_frame_host(settings.values["homeassistant"]["url"])
    except ValueError:
        return ""


def wall_settings_view() -> dict:
    """What Settings → Wall screen shows: on or off, its addresses, who may show it, and the screens using it."""
    on, https = settings.values["wall"]["enabled"], settings.values["https"]
    return {"enabled": on, "running": wall_listener.running, "problem": wall_listener.problem if on else "",
            "port": int(os.environ.get("BOXBEACON_WALL_PORT") or 8082),
            "https_port": int(os.environ.get("BOXBEACON_WALL_HTTPS_PORT") or 8445),
            "https_on": https["enabled"], "https_running": wall_https_listener.running,
            "https_problem": wall_https_listener.problem if on and https["enabled"] else "",
            "https_addresses": https["addresses"],
            "path": f"/wall/{settings.wall_secret()}/" if on else "",
            "frame_from": settings.values["wall"]["frame_from"],
            "home_assistant": home_assistant_host(),
            "screens": screens.recent() if on else []}


@app.get("/api/wall")
async def get_wall():
    return wall_settings_view()


@app.put("/api/wall")
async def switch_wall(request: Request):
    """Switch the wall screen on (opening its port) or off (closing it)."""
    body = await json_object(request)
    if not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, 'Send {"enabled": true} or {"enabled": false}.')
    settings.set_wall(body["enabled"])
    await start_https()  # opens or closes both wall screen ports
    if not body["enabled"]:
        screens.clear()
    return wall_settings_view()


@app.put("/api/wall/frames")
async def wall_frames(request: Request):
    """Choose the pages allowed to show the wall screen inside themselves, such as Home Assistant."""
    body = await json_object(request)
    try:
        settings.set_wall_frames(body.get("allowed"))
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return wall_settings_view()


@app.post("/api/wall/new-address")
async def new_wall_address():
    """Replace the secret address. Screens using the old one stop at their next refresh."""
    settings.new_wall_address()
    screens.clear()
    return wall_settings_view()


# ------------------------------------------------------------------ sign-in on site (Settings)
def signin_view(request: Request | None = None) -> dict:
    """What Settings → Sign-in on site shows. The client secret is never sent back, only whether it's saved."""
    https, saved = settings.values["https"], settings.values["entra"]
    port = int(os.environ.get("BOXBEACON_HTTPS_PORT") or 8444)
    suffix = "" if port == 443 else f":{port}"
    return {
        "https": {"enabled": https["enabled"], "addresses": https["addresses"], "port": port,
                  "running": https_listener.running, "problem": https_listener.problem if https["enabled"] else "",
                  "links": [f"https://{a if ':' not in a else '[' + a + ']'}{suffix}/" for a in https["addresses"]],
                  "fingerprint": certificates.ca_fingerprint() if https["enabled"] else "",
                  "expires": certificates.expires() if https["enabled"] else None},
        "entra": {"enabled": saved["enabled"], "ready": settings.entra_ready(), "tenant": saved["tenant"],
                  "client_id": saved["client_id"], "secret_set": bool(saved["secret"]), "allowed": saved["allowed"],
                  "redirects": [f"https://{a if ':' not in a else '[' + a + ']'}{suffix}/auth/entra/callback"
                                for a in https["addresses"]]},
        "you": getattr(request.state, "user", None) if request else None,
    }


@app.get("/api/signin")
async def get_signin(request: Request):
    return signin_view(request)


@app.put("/api/signin/https")
async def save_https(request: Request):
    """Switch the local HTTPS address on or off, and set the addresses its certificate covers."""
    body = await json_object(request)
    if not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, 'Send {"enabled": true, "addresses": "192.168.10.50"}.')
    try:
        settings.set_https(body["enabled"], body.get("addresses"))
    except ValueError as problem:
        raise HTTPException(400, str(problem)) from None
    await start_https()
    return signin_view(request)


@app.put("/api/signin/entra")
async def save_entra(request: Request):
    """Save Microsoft Entra sign-in. Everyone signed in with Microsoft signs in again."""
    body = await json_object(request)
    try:
        settings.set_entra(bool(body.get("enabled")), body.get("tenant", ""), body.get("client_id", ""),
                           body.get("secret", ""), body.get("allowed"))
    except ValueError as problem:
        raise HTTPException(400, str(problem)) from None
    apply_entra()
    return signin_view(request)


@app.delete("/api/signin/entra")
async def clear_entra(request: Request):
    """Forget the Entra settings, client secret included."""
    settings.forget_entra()
    apply_entra()
    return signin_view(request)


@app.get("/api/signin/certificate")
async def download_certificate():
    """The local CA certificate, to install on PCs and phones so they trust Box Beacon's HTTPS address."""
    pem = await asyncio.to_thread(certificates.ca_pem)
    return Response(pem, media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition": 'attachment; filename="BoxBeacon-local-CA.crt"'})
